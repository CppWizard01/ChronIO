open Base
open Hardcaml
open Signal
open Always

module I = struct
  type 'a t = {
    clk : 'a;
    rst : 'a;

    sck  : 'a;
    cs_n : 'a;
    mosi : 'a;

    imem_dout : 'a [@bits 32];

    rx_dout : 'a [@bits 16];
    rx_rdy  : 'a [@bits 4];
    tx_rdy  : 'a [@bits 4];

    lane_en   : 'a [@bits 4];
    lane_halt : 'a [@bits 4];
  } [@@deriving hardcaml]
end

module O = struct
  type 'a t = {
    miso    : 'a;
    miso_oe : 'a;

    imem_we   : 'a;
    imem_re   : 'a;
    imem_addr : 'a [@bits 10];
    imem_din  : 'a [@bits 32];

    tx_we     : 'a;
    rx_re     : 'a;
    fifo_lane : 'a [@bits 2];
    tx_din    : 'a [@bits 16];

    cfg_lane    : 'a [@bits 2];
    cfg_en_we   : 'a;
    cfg_en      : 'a;
    cfg_halt_we : 'a;
    cfg_halt    : 'a;
    cfg_pc_we   : 'a;
    cfg_pc      : 'a [@bits 10];
    irq_clr     : 'a;
  } [@@deriving hardcaml]
end

module State = struct
  type t =
    | Cmd
    | Read_id
    | Wimem_ah
    | Wimem_al
    | Wimem_d
    | Rimem_ah
    | Rimem_al
    | Rimem_d
    | Lctrl_b1
    | Lctrl_pch
    | Lctrl_pcl
    | Tx_lane
    | Tx_d
    | Rx_lane
    | Rx_d
    | Status
  [@@deriving sexp_of, compare, enumerate]
end

let create (i : _ I.t) : _ O.t =
  let spec        = Reg_spec.create ~clock:i.clk ~clear:i.rst () in
  let spec_cs     = Reg_spec.override spec ~clear_to:(ones 2) in
  let spec_no_rst = Reg_spec.create ~clock:i.clk () in

  let sck_sr  = Variable.reg spec    ~width:3 in
  let cs_sr   = Variable.reg spec_cs ~width:2 in
  let mosi_sr = Variable.reg spec    ~width:2 in

  let cs_active = ~:(bit cs_sr.value 1) in
  let sck_rise  = ~:(bit sck_sr.value 2) &: bit sck_sr.value 1 in
  let sck_fall  = bit sck_sr.value 2 &: ~:(bit sck_sr.value 1) in
  let mosi_sync = bit mosi_sr.value 1 in

  let bit_cnt   = Variable.reg spec ~width:3 in
  let rx_shift  = Variable.reg spec ~width:7 in
  let tx_shift  = Variable.reg spec ~width:8 in
  let rx_next   = rx_shift.value @: mosi_sync in
  let byte_done = cs_active &: sck_rise &: (bit_cnt.value ==:. 7) in

  let sm          = State_machine.create (module State) spec in
  let byte_idx    = Variable.reg spec ~width:3 in
  let imem_we     = Variable.reg spec ~width:1 in
  let imem_re     = Variable.reg spec ~width:1 in
  let imem_re_d1  = Variable.reg spec ~width:1 in
  let tx_we           = Variable.reg spec ~width:1 in
  let rx_re           = Variable.reg spec ~width:1 in
  let rx_peek_req     = Variable.reg spec ~width:1 in
  let cfg_en_we       = Variable.reg spec ~width:1 in
  let cfg_halt_we     = Variable.reg spec ~width:1 in
  let cfg_pc_we       = Variable.reg spec ~width:1 in
  let irq_clr         = Variable.reg spec ~width:1 in

  let imem_addr       = Variable.reg spec_no_rst ~width:10 in
  let data_buf        = Variable.reg spec_no_rst ~width:32 in
  let fifo_lane       = Variable.reg spec_no_rst ~width:2 in
  let cfg_lane        = Variable.reg spec_no_rst ~width:2 in
  let cfg_en          = Variable.reg spec_no_rst ~width:1 in
  let cfg_halt        = Variable.reg spec_no_rst ~width:1 in
  let lctrl_en_pend   = Variable.reg spec_no_rst ~width:1 in
  let lctrl_halt_pend = Variable.reg spec_no_rst ~width:1 in

  let live_status = i.rx_rdy @: i.tx_rdy in

  compile [
    sck_sr  <-- (select sck_sr.value 1 0 @: i.sck);
    cs_sr   <-- (bit cs_sr.value 0 @: i.cs_n);
    mosi_sr <-- (bit mosi_sr.value 0 @: i.mosi);

    if_ (~:cs_active) [
      bit_cnt  <-- zero 3;
      rx_shift <-- zero 7;
    ] @@ elif sck_rise [
      rx_shift <-- select rx_next 6 0;
      bit_cnt  <-- bit_cnt.value +:. 1;
    ] [];

    imem_we     <-- gnd;
    imem_re     <-- gnd;
    imem_re_d1  <-- imem_re.value;
    tx_we       <-- gnd;
    rx_re       <-- gnd;
    rx_peek_req <-- gnd;
    cfg_en_we   <-- gnd;
    cfg_halt_we <-- gnd;
    cfg_pc_we   <-- gnd;
    irq_clr     <-- gnd;

    when_ (imem_we.value |: imem_re.value) [
      imem_addr <-- imem_addr.value +:. 1;
    ];

    when_ (cs_active &: imem_re_d1.value) [
      tx_shift <-- select i.imem_dout 31 24;
      data_buf <-- (select data_buf.value 31 24 @: select i.imem_dout 23 0);
    ];

    when_ (cs_active &: rx_peek_req.value) [
      tx_shift <-- select i.rx_dout 15 8;
      data_buf <-- (select data_buf.value 31 8 @: select i.rx_dout 7 0);
    ];

    if_ (~:cs_active) [
      sm.set_next Cmd;
      byte_idx <-- zero 3;
      tx_shift <-- live_status;
    ] [
      when_ (sck_fall &: (bit_cnt.value <>:. 0)) [
        tx_shift <-- (select tx_shift.value 6 0 @: gnd);
      ];

      when_ byte_done [
        sm.switch [
          Cmd, [
            byte_idx <-- zero 3;
            switch rx_next [
              of_int ~width:8 0x00, [
                tx_shift <-- of_int ~width:8 0x43;
                byte_idx <-- of_int ~width:3 1;
                sm.set_next Read_id;
              ];
              of_int ~width:8 0x01, [ sm.set_next Wimem_ah ];
              of_int ~width:8 0x02, [ sm.set_next Rimem_ah ];
              of_int ~width:8 0x03, [ sm.set_next Lctrl_b1 ];
              of_int ~width:8 0x04, [ sm.set_next Tx_lane ];
              of_int ~width:8 0x05, [ sm.set_next Rx_lane ];
              of_int ~width:8 0x06, [
                tx_shift <-- (i.lane_halt @: i.lane_en);
                irq_clr  <-- vdd;
                sm.set_next Status;
              ];
            ];
          ];

          Read_id, [
            tx_shift <-- mux byte_idx.value
              [ zero 8;
                of_int ~width:8 0x68;
                of_int ~width:8 0x72;
                of_int ~width:8 0x6F;
                of_int ~width:8 0x6E;
                of_int ~width:8 0x49;
                of_int ~width:8 0x4F;
                zero 8;
              ];
            when_ (byte_idx.value <>:. 7) [
              byte_idx <-- byte_idx.value +:. 1;
            ];
          ];

          Wimem_ah, [
            imem_addr <-- (select rx_next 1 0 @: select imem_addr.value 7 0);
            sm.set_next Wimem_al;
          ];
          Wimem_al, [
            imem_addr <-- (select imem_addr.value 9 8 @: rx_next);
            byte_idx  <-- zero 3;
            sm.set_next Wimem_d;
          ];
          Wimem_d, [
            data_buf <-- (select data_buf.value 23 0 @: rx_next);
            if_ (byte_idx.value ==:. 3) [
              imem_we  <-- vdd;
              byte_idx <-- zero 3;
            ] [
              byte_idx <-- byte_idx.value +:. 1;
            ];
          ];

          Rimem_ah, [
            imem_addr <-- (select rx_next 1 0 @: select imem_addr.value 7 0);
            sm.set_next Rimem_al;
          ];
          Rimem_al, [
            imem_addr <-- (select imem_addr.value 9 8 @: rx_next);
            imem_re   <-- vdd;
            byte_idx  <-- zero 3;
            sm.set_next Rimem_d;
          ];
          Rimem_d, [
            switch byte_idx.value [
              of_int ~width:3 0, [
                tx_shift <-- select data_buf.value 23 16;
                byte_idx <-- of_int ~width:3 1;
              ];
              of_int ~width:3 1, [
                tx_shift <-- select data_buf.value 15 8;
                byte_idx <-- of_int ~width:3 2;
              ];
              of_int ~width:3 2, [
                tx_shift <-- select data_buf.value 7 0;
                byte_idx <-- of_int ~width:3 3;
              ];
              of_int ~width:3 3, [
                imem_re  <-- vdd;
                byte_idx <-- zero 3;
              ];
            ];
          ];

          Lctrl_b1, [
            cfg_en   <-- bit rx_next 6;
            cfg_halt <-- bit rx_next 4;
            cfg_lane <-- select rx_next 1 0;
            if_ (bit rx_next 3) [
              lctrl_en_pend   <-- bit rx_next 7;
              lctrl_halt_pend <-- bit rx_next 5;
              sm.set_next Lctrl_pch;
            ] [
              cfg_en_we   <-- bit rx_next 7;
              cfg_halt_we <-- bit rx_next 5;
              sm.set_next Cmd;
            ];
          ];
          Lctrl_pch, [
            imem_addr <-- (select rx_next 1 0 @: select imem_addr.value 7 0);
            sm.set_next Lctrl_pcl;
          ];
          Lctrl_pcl, [
            imem_addr   <-- (select imem_addr.value 9 8 @: rx_next);
            cfg_pc_we   <-- vdd;
            cfg_en_we   <-- lctrl_en_pend.value;
            cfg_halt_we <-- lctrl_halt_pend.value;
            sm.set_next Cmd;
          ];

          Tx_lane, [
            fifo_lane <-- select rx_next 1 0;
            byte_idx  <-- zero 3;
            sm.set_next Tx_d;
          ];
          Tx_d, [
            data_buf <-- (select data_buf.value 23 0 @: rx_next);
            if_ (byte_idx.value ==:. 0) [
              byte_idx <-- of_int ~width:3 1;
            ] [
              tx_we    <-- vdd;
              byte_idx <-- zero 3;
            ];
          ];

          Rx_lane, [
            fifo_lane   <-- select rx_next 1 0;
            rx_peek_req <-- vdd;
            byte_idx    <-- zero 3;
            sm.set_next Rx_d;
          ];
          Rx_d, [
            if_ (byte_idx.value ==:. 0) [
              tx_shift <-- select data_buf.value 7 0;
              rx_re    <-- vdd;
              byte_idx <-- of_int ~width:3 1;
            ] [
              rx_peek_req <-- vdd;
              byte_idx    <-- zero 3;
            ];
          ];

          Status, [
            tx_shift <-- live_status;
          ];
        ];
      ];
    ];
  ];

  { O.
    miso        = bit tx_shift.value 7;
    miso_oe     = cs_active;
    imem_we     = imem_we.value;
    imem_re     = imem_re.value;
    imem_addr   = imem_addr.value;
    imem_din    = data_buf.value;
    tx_we       = tx_we.value;
    rx_re       = rx_re.value;
    fifo_lane   = fifo_lane.value;
    tx_din      = select data_buf.value 15 0;
    cfg_lane    = cfg_lane.value;
    cfg_en_we   = cfg_en_we.value;
    cfg_en      = cfg_en.value;
    cfg_halt_we = cfg_halt_we.value;
    cfg_halt    = cfg_halt.value;
    cfg_pc_we   = cfg_pc_we.value;
    cfg_pc      = imem_addr.value;
    irq_clr     = irq_clr.value;
  }
