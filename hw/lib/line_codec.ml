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
    crc32       : 'a;
    diff_en     : 'a;
    crc_auto    : 'a;
    cfg_cnt     : 'a [@bits 5];
    busy        : 'a;
    tx_pin_we   : 'a;
    tx_line_bit  : 'a;
    osr_shift    : 'a;
    tx_apull_sel : 'a;
    tx_pull      : 'a;
    isr_shift   : 'a;
    isr_bit     : 'a;
    rx_push     : 'a;
  } [@@deriving hardcaml]
end

let create (i : _ I.t) : _ O.t =
  let spec        = Reg_spec.create ~clock:i.clk ~clear:i.rst () in
  let spec_1      = Reg_spec.override spec ~clear_to:(of_int ~width:16 1) in
  let spec_hi1    = Reg_spec.override spec ~clear_to:vdd in
  let spec_st1    = Reg_spec.override spec ~clear_to:(of_int ~width:2 1) in
  let spec_txdef  = Reg_spec.override spec ~clear_to:(of_int ~width:8 0x30) in
  let spec_rxdef  = Reg_spec.override spec ~clear_to:(of_int ~width:8 0xAA) in
  let spec_no_rst = Reg_spec.create ~clock:i.clk () in

  let serdiv         = Variable.reg spec        ~width:16 in
  let sercfg         = Variable.reg spec        ~width:16 in
  let lccfg          = Variable.reg spec        ~width:16 in
  let busy           = Variable.reg spec        ~width:1 in
  let half           = Variable.reg spec        ~width:1 in
  let stuff_stall    = Variable.reg spec        ~width:1 in
  let tx_was_stuffed = Variable.reg spec        ~width:1 in
  let div_cnt        = Variable.reg spec_1      ~width:16 in
  let tx_ones        = Variable.reg spec        ~width:3 in
  let rx_ones        = Variable.reg spec        ~width:3 in
  let tx_last_bit    = Variable.reg spec_hi1    ~width:1 in
  let rx_last_bit    = Variable.reg spec_hi1    ~width:1 in
  let tx_state       = Variable.reg spec_st1    ~width:2 in
  let rx_prev        = Variable.reg spec_hi1    ~width:1 in
  let tx_lut         = Array.init 4 ~f:(fun _ -> Variable.reg spec_txdef ~width:8) in
  let rx_lut         = Variable.reg spec_rxdef  ~width:8 in

  let cfg_tx  = Variable.reg spec_no_rst ~width:1 in
  let cfg_rx  = Variable.reg spec_no_rst ~width:1 in
  let cfg_op  = Variable.reg spec_no_rst ~width:2 in
  let cfg_cnt = Variable.reg spec_no_rst ~width:5 in
  let rem     = Variable.reg spec_no_rst ~width:5 in
  let tx_hold = Variable.reg spec_no_rst ~width:1 in
  let rx_p0   = Variable.reg spec_no_rst ~width:1 in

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

  let bit_start      = ~:two_phase |: ~:(half.value) in
  let bit_end        = ~:two_phase |: half.value in
  let inv_op         = cfg_op.value ==:. 2 in
  let auto_op        = cfg_op.value ==:. 1 in
  let tx_stuffed_now = cfg_tx.value &: stuff_en &: stuff_stall.value in
  let tx_stuffed_bit = mux2 stuff_same ~:(tx_last_bit.value) gnd in
  let tx_b           = i.osr_bit ^: inv_op in
  let tx_sym_bit     = mux2 tx_stuffed_now tx_stuffed_bit tx_b in
  let cur_state_byte = mux tx_state.value (List.init 4 ~f:(fun k -> tx_lut.(k).value)) in
  let tx_entry       = mux2 tx_sym_bit (select cur_state_byte 7 4) (select cur_state_byte 3 0) in
  let tx_p0          = bit tx_entry 0 in
  let tx_p1          = bit tx_entry 1 in
  let tx_next_state  = select tx_entry 3 2 in
  let tx_same_ones   = mux2 (tx_b ==: tx_last_bit.value) (tx_ones.value +:. 1) (of_int ~width:3 1) in
  let tx_1_ones      = mux2 tx_b (tx_ones.value +:. 1) (zero 3) in
  let tx_pay_ones    = mux2 stuff_same tx_same_ones tx_1_ones in
  let tx_pay_stall   = stuff_en &: (tx_pay_ones >=: stuff_len) in
  let next_tx_ones   = mux2 tx_stuffed_now (mux2 stuff_same (of_int ~width:3 1) (zero 3)) tx_pay_ones in
  let next_stuff_stall = mux2 tx_stuffed_now gnd tx_pay_stall in
  let tx_bit_stuffed = mux2 two_phase tx_was_stuffed.value tx_stuffed_now in

  let rx_active    = cfg_rx.value &: ~:tx_bit_stuffed in
  let rx_cur_p0    = mux2 two_phase rx_p0.value raw_in in
  let rx_idx       = rx_prev.value @: rx_cur_p0 @: raw_in in
  let rx_dec       = mux rx_idx (bits_lsb rx_lut.value) in
  let rx_b         = rx_dec ^: inv_op in
  let rx_drop      = stuff_en &: (rx_ones.value >=: stuff_len) in
  let rx_same_ones = mux2 (rx_b ==: rx_last_bit.value) (rx_ones.value +:. 1) (of_int ~width:3 1) in
  let rx_1_ones    = mux2 rx_b (rx_ones.value +:. 1) (zero 3) in
  let next_rx_ones = mux2 rx_drop (mux2 stuff_same (of_int ~width:3 1) (zero 3)) (mux2 stuff_same rx_same_ones rx_1_ones) in

  let tx_stream_cont = stream_en &: auto_op &: cfg_tx.value &: ~:(cfg_rx.value) &: ~:(i.tx_empty) in
  let rx_stream_cont = stream_en &: auto_op &: cfg_rx.value &: ~:(cfg_tx.value) &: ~:(i.rx_full) in

  let tx_pin_we    = step_tick &: cfg_tx.value in
  let tx_line_bit  = mux2 (two_phase &: half.value) tx_hold.value tx_p0 in
  let osr_shift    = step_tick &: cfg_tx.value &: bit_start &: ~:tx_stuffed_now in
  let tx_apull_sel = auto_op &: i.osr_empty &: ~:(i.tx_empty) in
  let tx_pull      = osr_shift &: tx_apull_sel in
  let isr_shift    = step_tick &: rx_active &: bit_end &: ~:rx_drop in
  let isr_bit      = rx_b in
  let rx_push      = isr_shift &: auto_op &: i.isr_next_full &: ~:(i.rx_full) in
  let payload_done = bit_end &: ~:tx_bit_stuffed &: (~:(cfg_rx.value) |: ~:rx_drop) in

  compile [
    when_ i.serdiv_we [ serdiv <-- i.sfr_din ];
    when_ i.sercfg_we [ sercfg <-- i.sfr_din ];
    when_ i.lccfg_we  [ lccfg  <-- i.sfr_din ];
    when_ i.lut_we [
      switch i.lut_idx
        (List.init 4 ~f:(fun k -> of_int ~width:3 k, [ tx_lut.(k) <-- i.lut_data ])
         @ [ of_int ~width:3 4, [ rx_lut <-- i.lut_data ] ]);
    ];

    if_ i.start [
      busy           <-- vdd;
      half           <-- gnd;
      tx_was_stuffed <-- gnd;
      div_cnt        <-- serdiv_eff;
      cfg_tx         <-- i.start_tx;
      cfg_rx         <-- i.start_rx;
      cfg_op         <-- i.start_op;
      cfg_cnt        <-- i.start_cnt;
      rem            <-- i.start_cnt;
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
        when_ two_phase [
          half <-- ~:(half.value);
        ];
        when_ (bit_start &: cfg_tx.value) [
          tx_state       <-- tx_next_state;
          tx_hold        <-- tx_p1;
          tx_was_stuffed <-- tx_stuffed_now;
          tx_ones        <-- next_tx_ones;
          stuff_stall    <-- next_stuff_stall;
          tx_last_bit    <-- tx_sym_bit;
        ];
        when_ (two_phase &: ~:(half.value) &: cfg_rx.value) [
          rx_p0 <-- raw_in;
        ];
        when_ (bit_end &: rx_active) [
          rx_prev     <-- raw_in;
          rx_ones     <-- next_rx_ones;
          rx_last_bit <-- rx_b;
        ];
        when_ payload_done [
          if_ rem_le1 [
            if_ (tx_stream_cont |: rx_stream_cont) [
              rem <-- cfg_cnt.value;
            ] [
              busy <-- gnd;
            ];
          ] [
            rem <-- rem.value -:. 1;
          ];
        ];
      ];
    ] [];

    when_ (i.stuff_rst &: ~:step_tick) [
      tx_ones        <-- zero 3;
      rx_ones        <-- zero 3;
      stuff_stall    <-- gnd;
      tx_was_stuffed <-- gnd;
      tx_last_bit    <-- vdd;
      rx_last_bit    <-- vdd;
      tx_state       <-- of_int ~width:2 1;
      rx_prev        <-- vdd;
    ];

    when_ (i.cdr_rst &: ~:step_tick &: ~:(i.start)) [
      div_cnt <-- serdiv_eff;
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
    busy   = busy.value;
    tx_pin_we;
    tx_line_bit;
    osr_shift;
    tx_apull_sel;
    tx_pull;
    isr_shift;
    isr_bit;
    rx_push;
  }
