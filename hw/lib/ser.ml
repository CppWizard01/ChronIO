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
    sfr_din       : 'a [@bits 16];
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
    isr_next_full : 'a;
    rx_full       : 'a;
  } [@@deriving hardcaml]
end

module O = struct
  type 'a t = {
    serdiv      : 'a [@bits 16];
    sercfg      : 'a [@bits 16];
    lccfg       : 'a [@bits 16];
    msb_first   : 'a;
    eth_crc     : 'a;
    diff_en     : 'a;
    busy        : 'a;
    tx_pin_we   : 'a;
    tx_line_bit : 'a;
    osr_shift   : 'a;
    tx_pull     : 'a;
    isr_shift   : 'a;
    isr_bit     : 'a;
    rx_push     : 'a;
  } [@@deriving hardcaml]
end

let create (i : _ I.t) : _ O.t =
  let spec        = Reg_spec.create ~clock:i.clk ~clear:i.rst () in
  let spec_1      = Reg_spec.override spec ~clear_to:(of_int ~width:16 1) in
  let spec_hi1    = Reg_spec.override spec ~clear_to:vdd in
  let spec_no_rst = Reg_spec.create ~clock:i.clk () in

  let serdiv      = Variable.reg spec        ~width:16 in
  let sercfg      = Variable.reg spec        ~width:16 in
  let lccfg       = Variable.reg spec        ~width:16 in
  let busy        = Variable.reg spec        ~width:1 in
  let half        = Variable.reg spec        ~width:1 in
  let stuff_stall = Variable.reg spec        ~width:1 in
  let div_cnt     = Variable.reg spec_1      ~width:16 in
  let tx_ones     = Variable.reg spec        ~width:3 in
  let rx_ones     = Variable.reg spec        ~width:3 in
  let tx_last_bit = Variable.reg spec_hi1    ~width:1 in
  let rx_last_bit = Variable.reg spec_hi1    ~width:1 in
  let nrzi_tx     = Variable.reg spec_hi1    ~width:1 in
  let nrzi_rx     = Variable.reg spec_hi1    ~width:1 in

  let cfg_tx  = Variable.reg spec_no_rst ~width:1 in
  let cfg_rx  = Variable.reg spec_no_rst ~width:1 in
  let cfg_op  = Variable.reg spec_no_rst ~width:2 in
  let rem     = Variable.reg spec_no_rst ~width:5 in
  let tx_hold = Variable.reg spec_no_rst ~width:1 in

  let msb_first   = bit sercfg.value 2 in
  let eth_crc     = bit lccfg.value 5 in
  let diff_en     = bit lccfg.value 7 in
  let lc          = select lccfg.value 2 0 in
  let stuff_en    = bit lccfg.value 3 in
  let dpll_en     = bit lccfg.value 4 in
  let stuff_can   = bit lccfg.value 6 in
  let ext_clk     = bit sercfg.value 3 in
  let clk_pin     = select sercfg.value 7 4 in
  let want_rise   = ~:(bit sercfg.value 0 ^: bit sercfg.value 1) in
  let serdiv_eff  = select serdiv.value 15 1 @: (bit serdiv.value 0 |: (select serdiv.value 15 1 ==:. 0)) in
  let serdiv_half = mux2 (select serdiv_eff 15 1 ==:. 0) (of_int ~width:16 1) (gnd @: select serdiv_eff 15 1) in
  let div_le1     = select div_cnt.value 15 1 ==:. 0 in
  let rem_le1     = select rem.value 4 1 ==:. 0 in

  let raw_in    = mux i.in_base (bits_lsb i.pins_in) in
  let prv_in    = mux i.in_base (bits_lsb i.pins_prev) in
  let clk_cur   = mux clk_pin (bits_lsb i.pins_in) in
  let clk_prv   = mux clk_pin (bits_lsb i.pins_prev) in
  let ext_edge  = mux2 want_rise (~:clk_prv &: clk_cur) (clk_prv &: ~:clk_cur) in
  let step_tick = busy.value &: mux2 ext_clk ext_edge div_le1 in

  let inv_op         = cfg_op.value ==:. 2 in
  let auto_op        = cfg_op.value ==:. 1 in
  let tx_stuffed_now = cfg_tx.value &: stuff_en &: stuff_stall.value in
  let tx_stuffed_bit = mux2 stuff_can ~:(tx_last_bit.value) gnd in
  let tx_b           = i.osr_bit ^: inv_op in
  let tx_out_nrzi    = mux2 (mux2 tx_stuffed_now tx_stuffed_bit tx_b) nrzi_tx.value ~:(nrzi_tx.value) in
  let tx_can_ones    = mux2 (tx_b ==: tx_last_bit.value) (tx_ones.value +:. 1) (of_int ~width:3 1) in
  let tx_usb_ones    = mux2 tx_b (tx_ones.value +:. 1) (zero 3) in
  let tx_pay_ones    = mux2 stuff_can tx_can_ones tx_usb_ones in
  let tx_pay_stall   = stuff_en &: mux2 stuff_can (tx_pay_ones >=:. 5) (tx_pay_ones >=:. 6) in
  let next_tx_ones   = mux2 tx_stuffed_now (zero 3) tx_pay_ones in
  let next_stuff_stall = mux2 tx_stuffed_now gnd tx_pay_stall in

  let rx_active    = cfg_rx.value &: ~:tx_stuffed_now in
  let rx_dec       = mux2 (lc ==:. 1) (raw_in ==: nrzi_rx.value) raw_in in
  let rx_b         = rx_dec ^: inv_op in
  let rx_drop      = stuff_en &: (rx_ones.value >=: mux2 stuff_can (of_int ~width:3 5) (of_int ~width:3 6)) in
  let rx_can_ones  = mux2 (rx_b ==: rx_last_bit.value) (rx_ones.value +:. 1) (of_int ~width:3 1) in
  let rx_usb_ones  = mux2 rx_b (rx_ones.value +:. 1) (zero 3) in
  let next_rx_ones = mux2 rx_drop (zero 3) (mux2 stuff_can rx_can_ones rx_usb_ones) in
  let is_manch     = lc ==:. 2 in

  let tx_pin_we    = step_tick &: cfg_tx.value in
  let tx_line_bit  =
    mux2 is_manch
      (mux2 half.value tx_hold.value ~:tx_b)
      (mux2 (lc ==:. 1) tx_out_nrzi (mux2 tx_stuffed_now tx_stuffed_bit tx_b))
  in
  let osr_shift    = step_tick &: cfg_tx.value &: mux2 is_manch ~:(half.value) ~:tx_stuffed_now in
  let tx_pull      = osr_shift &: auto_op &: i.osr_empty &: ~:(i.tx_empty) in
  let isr_shift    = step_tick &: mux2 is_manch (half.value &: cfg_rx.value) (rx_active &: ~:rx_drop) in
  let isr_bit      = mux2 is_manch (raw_in ^: inv_op) rx_b in
  let rx_push      = isr_shift &: auto_op &: i.isr_next_full &: ~:(i.rx_full) in
  let payload_done = mux2 is_manch half.value (~:tx_stuffed_now &: (~:(cfg_rx.value) |: ~:rx_drop)) in

  compile [
    when_ i.serdiv_we [ serdiv <-- i.sfr_din ];
    when_ i.sercfg_we [ sercfg <-- i.sfr_din ];
    when_ i.lccfg_we  [ lccfg  <-- i.sfr_din ];

    if_ i.start [
      busy    <-- vdd;
      half    <-- gnd;
      div_cnt <-- serdiv_eff;
      cfg_tx  <-- i.start_tx;
      cfg_rx  <-- i.start_rx;
      cfg_op  <-- i.start_op;
      rem     <-- i.start_cnt;
    ] @@ elif busy.value [
      when_ (~:ext_clk) [
        if_ div_le1 [
          div_cnt <-- serdiv_eff;
        ] @@ elif (dpll_en &: cfg_rx.value &: (raw_in ^: prv_in)) [
          div_cnt <-- serdiv_half;
        ] [
          div_cnt <-- div_cnt.value -:. 1;
        ];
      ];

      when_ step_tick [
        if_ is_manch [
          half <-- ~:(half.value);
          when_ (~:(half.value) &: cfg_tx.value) [
            tx_hold <-- tx_b;
          ];
        ] [
          when_ cfg_tx.value [
            tx_ones     <-- next_tx_ones;
            stuff_stall <-- next_stuff_stall;
            tx_last_bit <-- mux2 tx_stuffed_now tx_stuffed_bit tx_b;
            when_ (lc ==:. 1) [
              nrzi_tx <-- tx_out_nrzi;
            ];
          ];
          when_ rx_active [
            rx_ones     <-- next_rx_ones;
            rx_last_bit <-- rx_b;
            when_ (lc ==:. 1) [
              nrzi_rx <-- raw_in;
            ];
          ];
        ];

        when_ payload_done [
          if_ rem_le1 [
            busy <-- gnd;
          ] [
            rem <-- rem.value -:. 1;
          ];
        ];
      ];
    ] [];

    when_ (i.stuff_rst &: ~:step_tick) [
      tx_ones     <-- zero 3;
      rx_ones     <-- zero 3;
      stuff_stall <-- gnd;
      tx_last_bit <-- vdd;
      rx_last_bit <-- vdd;
      nrzi_tx     <-- vdd;
      nrzi_rx     <-- vdd;
    ];

    when_ (i.cdr_rst &: ~:step_tick &: ~:(i.start)) [
      div_cnt <-- serdiv_eff;
    ];
  ];

  { O.
    serdiv = serdiv.value;
    sercfg = sercfg.value;
    lccfg  = lccfg.value;
    msb_first;
    eth_crc;
    diff_en;
    busy   = busy.value;
    tx_pin_we;
    tx_line_bit;
    osr_shift;
    tx_pull;
    isr_shift;
    isr_bit;
    rx_push;
  }
