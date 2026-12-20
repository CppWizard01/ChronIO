open Hardcaml
open Signal
open Always

module I = struct
  type 'a t = {
    clk           : 'a;
    rst           : 'a;
    slot_en       : 'a;
    wait_start    : 'a;
    mode          : 'a [@bits 2];
    pol           : 'a [@bits 2];
    src_a         : 'a [@bits 4];
    src_b         : 'a [@bits 4];
    tmo_en        : 'a;
    resync_tcmp   : 'a;
    tmo_limit_we  : 'a;
    tmo_limit_din : 'a [@bits 16];
    in_base       : 'a [@bits 4];
    serdiv        : 'a [@bits 16];
    pins_in       : 'a [@bits 16];
    pins_prev     : 'a [@bits 16];
    evt           : 'a [@bits 8];
    isr_lo        : 'a [@bits 8];
    at_due        : 'a;
    ser_busy      : 'a;
    tx_empty      : 'a;
    rx_full       : 'a;
  } [@@deriving hardcaml]
end

module O = struct
  type 'a t = {
    tmo_limit      : 'a [@bits 16];
    waiting        : 'a;
    enter_wait     : 'a;
    wait_done      : 'a;
    tmo_flag_we    : 'a;
    tmo_flag_val   : 'a;
    timestamp_we   : 'a;
    resync_tcmp_en : 'a;
    evt_clr_en     : 'a;
    evt_clr_idx    : 'a [@bits 3];
    sync8_shift    : 'a;
    sync8_bit      : 'a;
  } [@@deriving hardcaml]
end

let create (i : _ I.t) : _ O.t =
  let spec        = Reg_spec.create ~clock:i.clk ~clear:i.rst () in
  let spec_no_rst = Reg_spec.create ~clock:i.clk () in

  let waiting   = Variable.reg spec ~width:1 in
  let tmo_limit = Variable.reg spec ~width:16 in

  let saved_mode      = Variable.reg spec_no_rst ~width:2 in
  let saved_pol       = Variable.reg spec_no_rst ~width:2 in
  let saved_a         = Variable.reg spec_no_rst ~width:4 in
  let saved_b         = Variable.reg spec_no_rst ~width:4 in
  let saved_tmo_en    = Variable.reg spec_no_rst ~width:1 in
  let saved_sync_tcmp = Variable.reg spec_no_rst ~width:1 in
  let tmo_cnt         = Variable.reg spec_no_rst ~width:16 in
  let sync8_div_cnt   = Variable.reg spec_no_rst ~width:16 in

  let tmo_expired    = select tmo_cnt.value 15 1 ==:. 0 in
  let sync8_tick     = select sync8_div_cnt.value 15 1 ==:. 0 in
  let serdiv_is_zero = select i.serdiv 15 1 ==:. 0 in
  let serdiv_clamped = select i.serdiv 15 1 @: (bit i.serdiv 0 |: serdiv_is_zero) in
  let sync8_shift    = waiting.value &: (saved_mode.value ==:. 2) &: sync8_tick in

  let pin1_idx        = i.in_base +:. 1 in
  let pin1_cur        = mux pin1_idx (bits_lsb i.pins_in) in
  let pin0_cur        = mux i.in_base (bits_lsb i.pins_in) in
  let pin0_prev       = mux i.in_base (bits_lsb i.pins_prev) in
  let sync8_bit       = pin0_cur in
  let sync8_next_byte = mux2 sync8_shift (select i.isr_lo 6 0 @: sync8_bit) i.isr_lo in
  let sync8_matched   = waiting.value &: (sync8_next_byte ==: (saved_b.value @: saved_a.value)) in

  let dual_pin_cases =
    [ pin1_cur &: pin0_prev &: ~:pin0_cur;
      pin1_cur &: ~:pin0_prev &: pin0_cur;
      ~:pin0_cur &: ~:pin1_cur;
      pin0_cur ^: pin1_cur;
    ]
  in

  let check_cond ~mode ~pol ~a ~b ~sync8_matched =
    let pin_cur = mux a (bits_lsb i.pins_in) in
    let pin_prv = mux a (bits_lsb i.pins_prev) in
    let single_pin_hit =
      mux pol [ ~:pin_cur; pin_cur; ~:pin_prv &: pin_cur; pin_prv &: ~:pin_cur ]
    in
    let dual_pin_hit = mux pol dual_pin_cases in
    let status_hit =
      mux (select a 1 0)
        [ i.at_due;
          mux (select b 2 0) (bits_lsb i.evt);
          ~:(i.ser_busy);
          mux2 (bit pol 0) ~:(i.rx_full) ~:(i.tx_empty);
        ]
    in
    mux mode [ single_pin_hit; dual_pin_hit; sync8_matched; status_hit ]
  in

  let now_hit  = check_cond ~mode:i.mode ~pol:i.pol ~a:i.src_a ~b:i.src_b ~sync8_matched:gnd in
  let wait_hit =
    check_cond
      ~mode:saved_mode.value
      ~pol:saved_pol.value
      ~a:saved_a.value
      ~b:saved_b.value
      ~sync8_matched
  in

  let enter_wait    = ~:(waiting.value) &: i.wait_start &: ~:now_hit in
  let instant_match = ~:(waiting.value) &: i.wait_start &: now_hit in
  let wait_match    = waiting.value &: wait_hit in
  let wait_timeout  = waiting.value &: ~:wait_hit &: i.slot_en &: saved_tmo_en.value &: tmo_expired in
  let wait_done     = wait_match |: wait_timeout in
  let cond_matched  = wait_match |: instant_match in

  let tmo_flag_we    = (~:(waiting.value) &: i.wait_start) |: wait_done in
  let tmo_flag_val   = wait_timeout in
  let timestamp_we   = cond_matched in
  let resync_tcmp_en = (wait_match &: saved_sync_tcmp.value) |: (instant_match &: i.resync_tcmp) in
  let evt_clr_en     =
    (wait_match &: (saved_mode.value ==:. 3) &: (select saved_a.value 1 0 ==:. 1) &: bit saved_pol.value 0)
    |: (instant_match &: (i.mode ==:. 3) &: (select i.src_a 1 0 ==:. 1) &: bit i.pol 0)
  in
  let evt_clr_idx = mux2 waiting.value (select saved_b.value 2 0) (select i.src_b 2 0) in

  compile [
    when_ i.tmo_limit_we [ tmo_limit <-- i.tmo_limit_din ];

    if_ enter_wait [
      waiting         <-- vdd;
      saved_mode      <-- i.mode;
      saved_pol       <-- i.pol;
      saved_a         <-- i.src_a;
      saved_b         <-- i.src_b;
      saved_tmo_en    <-- i.tmo_en;
      saved_sync_tcmp <-- i.resync_tcmp;
      tmo_cnt         <-- tmo_limit.value;
      sync8_div_cnt   <-- serdiv_clamped;
    ] 
    @@ elif waiting.value [
      when_ wait_done [ waiting <-- gnd ];

      when_ (~:wait_hit &: i.slot_en &: saved_tmo_en.value &: ~:tmo_expired) [
        tmo_cnt <-- tmo_cnt.value -:. 1;
      ];

      when_ (saved_mode.value ==:. 2) [
        if_ sync8_tick [
          sync8_div_cnt <-- serdiv_clamped;
        ] [
          sync8_div_cnt <-- sync8_div_cnt.value -:. 1;
        ];
      ];
    ] [];
  ];

  { O.
    tmo_limit = tmo_limit.value;
    waiting = waiting.value;
    enter_wait;
    wait_done;
    tmo_flag_we;
    tmo_flag_val;
    timestamp_we;
    resync_tcmp_en;
    evt_clr_en;
    evt_clr_idx;
    sync8_shift;
    sync8_bit;
  }
