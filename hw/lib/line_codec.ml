open Base
open Hardcaml
open Signal
open Always

module I = struct
  type 'a t = {
    clk           : 'a;
    rst           : 'a;
    serdiv_we     : 'a;
    sercfg_we     : 'a;
    lccfg_we      : 'a;
    lut_we        : 'a;
    lut_idx       : 'a [@bits 3];
    lut_data      : 'a [@bits 8];
    reg_din       : 'a [@bits 16];
    start         : 'a;
    start_tx      : 'a;
    start_rx      : 'a;
    start_cnt     : 'a [@bits 5];
    start_op      : 'a [@bits 2];
    stuff_rst     : 'a;
    cdr_rst       : 'a;
    in_base       : 'a [@bits 4];
    pins_in       : 'a [@bits 16];
    pins_prev     : 'a [@bits 16];
    osr_bit       : 'a;
    osr_empty     : 'a;
    tx_empty      : 'a;
    isr_will_fill : 'a;
    rx_full       : 'a;
  } [@@deriving hardcaml]
end

module O = struct
  type 'a t = {
    serdiv       : 'a [@bits 16];
    sercfg       : 'a [@bits 16];
    lccfg        : 'a [@bits 16];
    msb_first    : 'a;
    crc32        : 'a;
    diff_en      : 'a;
    crc_auto     : 'a;
    cfg_cnt      : 'a [@bits 5];
    busy         : 'a;
    tx_pin_we    : 'a;
    tx_line_bit  : 'a;
    osr_shift    : 'a;
    tx_auto_pull : 'a;
    tx_pull      : 'a;
    isr_shift    : 'a;
    isr_bit      : 'a;
    rx_push      : 'a;
  } [@@deriving hardcaml]
end

let create (i : _ I.t) : _ O.t =
  let spec             = Reg_spec.create ~clock:i.clk ~clear:i.rst () in
  let spec_init_1      = Reg_spec.override spec ~clear_to:(of_int ~width:16 1) in
  let spec_init_high   = Reg_spec.override spec ~clear_to:vdd in
  let spec_init_state1 = Reg_spec.override spec ~clear_to:(of_int ~width:2 1) in
  let spec_tx_lut      = Reg_spec.override spec ~clear_to:(of_int ~width:8 0x30) in
  let spec_rx_lut      = Reg_spec.override spec ~clear_to:(of_int ~width:8 0xAA) in
  let spec_no_rst      = Reg_spec.create ~clock:i.clk () in

  let serdiv        = Variable.reg spec             ~width:16 in
  let sercfg        = Variable.reg spec             ~width:16 in
  let lccfg         = Variable.reg spec             ~width:16 in
  let busy          = Variable.reg spec             ~width:1 in
  let is_p1         = Variable.reg spec             ~width:1 in
  let tx_stuff_next = Variable.reg spec             ~width:1 in
  let tx_stuffed_p0 = Variable.reg spec             ~width:1 in
  let div_cnt       = Variable.reg spec_init_1      ~width:16 in
  let tx_run        = Variable.reg spec             ~width:3 in
  let rx_run        = Variable.reg spec             ~width:3 in
  let tx_last_bit   = Variable.reg spec_init_high   ~width:1 in
  let rx_last_bit   = Variable.reg spec_init_high   ~width:1 in
  let tx_state      = Variable.reg spec_init_state1 ~width:2 in
  let rx_prev       = Variable.reg spec_init_high   ~width:1 in
  let tx_lut        = Array.init 4 ~f:(fun _ -> Variable.reg spec_tx_lut ~width:8) in
  let rx_lut        = Variable.reg spec_rx_lut      ~width:8 in

  let cfg_tx    = Variable.reg spec_no_rst ~width:1 in
  let cfg_rx    = Variable.reg spec_no_rst ~width:1 in
  let cfg_op    = Variable.reg spec_no_rst ~width:2 in
  let cfg_cnt   = Variable.reg spec_no_rst ~width:5 in
  let bits_left = Variable.reg spec_no_rst ~width:5 in
  let tx_p1_reg = Variable.reg spec_no_rst ~width:1 in
  let rx_p0     = Variable.reg spec_no_rst ~width:1 in

  let msb_first   = bit sercfg.value 2 in
  let two_phase   = bit lccfg.value 0 in
  let stuff_len   = select lccfg.value 3 1 in
  let stuff_en    = stuff_len <>:. 0 in
  let dpll_en     = bit lccfg.value 4 in
  let crc32       = bit lccfg.value 5 in
  let stuff_same  = bit lccfg.value 6 in
  let diff_en     = bit lccfg.value 7 in
  let stream_en   = bit lccfg.value 8 in
  let crc_auto    = bit lccfg.value 9 in
  let ext_clk     = bit sercfg.value 3 in
  let clk_pin     = select sercfg.value 7 4 in
  let use_rising  = ~:(bit sercfg.value 0 ^: bit sercfg.value 1) in
  let div_reload  = select serdiv.value 15 1 @: (bit serdiv.value 0 |: (select serdiv.value 15 1 ==:. 0)) in
  let div_half    = mux2 (select div_reload 15 1 ==:. 0) (of_int ~width:16 1) (gnd @: select div_reload 15 1) in
  let div_done    = select div_cnt.value 15 1 ==:. 0 in
  let last_bit    = select bits_left.value 4 1 ==:. 0 in

  let rx_in      = mux i.in_base (bits_lsb i.pins_in) in
  let rx_in_prev = mux i.in_base (bits_lsb i.pins_prev) in
  let clk_in     = mux clk_pin (bits_lsb i.pins_in) in
  let clk_prev   = mux clk_pin (bits_lsb i.pins_prev) in
  let ext_edge   = mux2 use_rising (~:clk_prev &: clk_in) (clk_prev &: ~:clk_in) in
  let step_tick  = busy.value &: mux2 ext_clk ext_edge div_done in

  let bit_start      = ~:two_phase |: ~:(is_p1.value) in
  let bit_end        = ~:two_phase |: is_p1.value in
  let invert_data    = cfg_op.value ==:. 2 in
  let auto_mode      = cfg_op.value ==:. 1 in
  let tx_stuffed_now = cfg_tx.value &: stuff_en &: tx_stuff_next.value in
  let tx_stuffed_bit = mux2 stuff_same ~:(tx_last_bit.value) gnd in
  let tx_bit         = i.osr_bit ^: invert_data in
  let tx_lut_in      = mux2 tx_stuffed_now tx_stuffed_bit tx_bit in
  let tx_lut_row     = mux tx_state.value (List.init 4 ~f:(fun k -> tx_lut.(k).value)) in
  let tx_entry       = mux2 tx_lut_in (select tx_lut_row 7 4) (select tx_lut_row 3 0) in
  let tx_p0          = bit tx_entry 0 in
  let tx_p1          = bit tx_entry 1 in
  let tx_next_state  = select tx_entry 3 2 in
  let tx_run_same    = mux2 (tx_bit ==: tx_last_bit.value) (tx_run.value +:. 1) (of_int ~width:3 1) in
  let tx_run_ones    = mux2 tx_bit (tx_run.value +:. 1) (zero 3) in
  let tx_run_payload = mux2 stuff_same tx_run_same tx_run_ones in
  let tx_hit_stuff   = stuff_en &: (tx_run_payload >=: stuff_len) in
  let next_tx_run    = mux2 tx_stuffed_now (mux2 stuff_same (of_int ~width:3 1) (zero 3)) tx_run_payload in
  let next_tx_stuff  = mux2 tx_stuffed_now gnd tx_hit_stuff in
  let tx_is_stuffed  = mux2 two_phase tx_stuffed_p0.value tx_stuffed_now in

  let rx_active   = cfg_rx.value &: ~:tx_is_stuffed in
  let rx_cur_p0   = mux2 two_phase rx_p0.value rx_in in
  let rx_idx      = rx_prev.value @: rx_cur_p0 @: rx_in in
  let rx_dec      = mux rx_idx (bits_lsb rx_lut.value) in
  let rx_bit      = rx_dec ^: invert_data in
  let rx_drop     = stuff_en &: (rx_run.value >=: stuff_len) in
  let rx_run_same = mux2 (rx_bit ==: rx_last_bit.value) (rx_run.value +:. 1) (of_int ~width:3 1) in
  let rx_run_ones = mux2 rx_bit (rx_run.value +:. 1) (zero 3) in
  let next_rx_run = mux2 rx_drop (mux2 stuff_same (of_int ~width:3 1) (zero 3)) (mux2 stuff_same rx_run_same rx_run_ones) in

  let tx_cont = stream_en &: auto_mode &: cfg_tx.value &: ~:(cfg_rx.value) &: ~:(i.tx_empty) in
  let rx_cont = stream_en &: auto_mode &: cfg_rx.value &: ~:(cfg_tx.value) &: ~:(i.rx_full) in

  let tx_pin_we    = step_tick &: cfg_tx.value in
  let tx_line_bit  = mux2 (two_phase &: is_p1.value) tx_p1_reg.value tx_p0 in
  let osr_shift    = step_tick &: cfg_tx.value &: bit_start &: ~:tx_stuffed_now in
  let tx_auto_pull = auto_mode &: i.osr_empty &: ~:(i.tx_empty) in
  let tx_pull      = osr_shift &: tx_auto_pull in
  let isr_shift    = step_tick &: rx_active &: bit_end &: ~:rx_drop in
  let isr_bit      = rx_bit in
  let rx_push      = isr_shift &: auto_mode &: i.isr_will_fill &: ~:(i.rx_full) in
  let payload_done = bit_end &: ~:tx_is_stuffed &: (~:(cfg_rx.value) |: ~:rx_drop) in

  compile [
    when_ i.serdiv_we [ serdiv <-- i.reg_din ];
    when_ i.sercfg_we [ sercfg <-- i.reg_din ];
    when_ i.lccfg_we  [ lccfg  <-- i.reg_din ];
    when_ i.lut_we [
      switch i.lut_idx
        (List.init 4 ~f:(fun k -> of_int ~width:3 k, [ tx_lut.(k) <-- i.lut_data ])
         @ [ of_int ~width:3 4, [ rx_lut <-- i.lut_data ] ]);
    ];

    if_ i.start [
      busy          <-- vdd;
      is_p1         <-- gnd;
      tx_stuffed_p0 <-- gnd;
      div_cnt       <-- div_reload;
      cfg_tx        <-- i.start_tx;
      cfg_rx        <-- i.start_rx;
      cfg_op        <-- i.start_op;
      cfg_cnt       <-- i.start_cnt;
      bits_left     <-- i.start_cnt;
    ] @@ elif busy.value [
      when_ (~:ext_clk) [
        if_ div_done [
          div_cnt <-- div_reload;
        ] @@ elif (dpll_en &: cfg_rx.value &: (rx_in ^: rx_in_prev)) [
          div_cnt <-- div_half;
        ] [
          div_cnt <-- div_cnt.value -:. 1;
        ];
      ];

      when_ step_tick [
        when_ two_phase [
          is_p1 <-- ~:(is_p1.value);
        ];
        when_ (bit_start &: cfg_tx.value) [
          tx_state      <-- tx_next_state;
          tx_p1_reg     <-- tx_p1;
          tx_stuffed_p0 <-- tx_stuffed_now;
          tx_run        <-- next_tx_run;
          tx_stuff_next <-- next_tx_stuff;
          tx_last_bit   <-- tx_lut_in;
        ];
        when_ (two_phase &: ~:(is_p1.value) &: cfg_rx.value) [
          rx_p0 <-- rx_in;
        ];
        when_ (bit_end &: rx_active) [
          rx_prev     <-- rx_in;
          rx_run      <-- next_rx_run;
          rx_last_bit <-- rx_bit;
        ];
        when_ payload_done [
          if_ last_bit [
            if_ (tx_cont |: rx_cont) [
              bits_left <-- cfg_cnt.value;
            ] [
              busy <-- gnd;
            ];
          ] [
            bits_left <-- bits_left.value -:. 1;
          ];
        ];
      ];
    ] [];

    when_ (i.stuff_rst &: ~:step_tick) [
      tx_run        <-- zero 3;
      rx_run        <-- zero 3;
      tx_stuff_next <-- gnd;
      tx_stuffed_p0 <-- gnd;
      tx_last_bit   <-- vdd;
      rx_last_bit   <-- vdd;
      tx_state      <-- of_int ~width:2 1;
      rx_prev       <-- vdd;
    ];

    when_ (i.cdr_rst &: ~:step_tick &: ~:(i.start)) [
      div_cnt <-- div_reload;
    ];

    when_ (i.cdr_rst &: stream_en &: ~:(i.start)) [
      busy <-- gnd;
    ];
  ];

  { O.
    serdiv = serdiv.value;
    sercfg = sercfg.value;
    lccfg  = lccfg.value;
    msb_first;
    crc32;
    diff_en;
    crc_auto;
    cfg_cnt = cfg_cnt.value;
    busy    = busy.value;
    tx_pin_we;
    tx_line_bit;
    osr_shift;
    tx_auto_pull;
    tx_pull;
    isr_shift;
    isr_bit;
    rx_push;
  }
