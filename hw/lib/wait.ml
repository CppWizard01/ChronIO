open Hardcaml
open Signal
open Always

module I = struct
  type 'a t = {
    clk       : 'a;
    rst       : 'a;
    slot_en   : 'a;
    arm       : 'a;
    mode      : 'a [@bits 2];
    pol       : 'a [@bits 2];
    src_a     : 'a [@bits 4];
    src_b     : 'a [@bits 4];
    tmo_en    : 'a;
    sync_tcmp : 'a;
    tmo_we    : 'a;
    tmo_din   : 'a [@bits 16];
    in_base   : 'a [@bits 4];
    serdiv    : 'a [@bits 16];
    pins_in   : 'a [@bits 16];
    pins_prev : 'a [@bits 16];
    evt       : 'a [@bits 8];
    isr_lo    : 'a [@bits 8];
    at_due    : 'a;
    ser_busy  : 'a;
    tx_empty  : 'a;
    rx_full   : 'a;
  } [@@deriving hardcaml]
end

module O = struct
  type 'a t = {
    tmo          : 'a [@bits 16];
    active       : 'a;
    arm_park     : 'a;
    wake         : 'a;
    t_we         : 'a;
    t_val        : 'a;
    tstamp_we    : 'a;
    sync_tcmp_en : 'a;
    evt_clr_en   : 'a;
    evt_clr_idx  : 'a [@bits 3];
    sync8_shift  : 'a;
    sync8_bit    : 'a;
  } [@@deriving hardcaml]
end

let create (i : _ I.t) : _ O.t =
  let spec        = Reg_spec.create ~clock:i.clk ~clear:i.rst () in
  let spec_no_rst = Reg_spec.create ~clock:i.clk () in

  let active = Variable.reg spec ~width:1 in
  let tmo    = Variable.reg spec ~width:16 in

  let cfg_mode   = Variable.reg spec_no_rst ~width:2 in
  let cfg_pol    = Variable.reg spec_no_rst ~width:2 in
  let cfg_a      = Variable.reg spec_no_rst ~width:4 in
  let cfg_b      = Variable.reg spec_no_rst ~width:4 in
  let cfg_tmo_en = Variable.reg spec_no_rst ~width:1 in
  let cfg_sync   = Variable.reg spec_no_rst ~width:1 in
  let tmo_rem    = Variable.reg spec_no_rst ~width:16 in
  let sync8_div  = Variable.reg spec_no_rst ~width:16 in

  let tmo_le1     = select tmo_rem.value 15 1 ==:. 0 in
  let div_le1     = select sync8_div.value 15 1 ==:. 0 in
  let serdiv_hi0  = select i.serdiv 15 1 ==:. 0 in
  let serdiv_eff  = select i.serdiv 15 1 @: (bit i.serdiv 0 |: serdiv_hi0) in
  let sync8_shift = active.value &: (cfg_mode.value ==:. 2) &: div_le1 in

  let p1          = i.in_base +:. 1 in
  let cur1        = mux p1 (bits_lsb i.pins_in) in
  let in_base_cur = mux i.in_base (bits_lsb i.pins_in) in
  let in_base_prv = mux i.in_base (bits_lsb i.pins_prev) in
  let sync8_bit   = in_base_cur in
  let sync8_byte  = mux2 sync8_shift (select i.isr_lo 6 0 @: sync8_bit) i.isr_lo in
  let sync8_hit   = active.value &: (sync8_byte ==: (cfg_b.value @: cfg_a.value)) in

  let pin2_cases  =
    [ cur1 &: in_base_prv &: ~:in_base_cur;
      cur1 &: ~:in_base_prv &: in_base_cur;
      ~:in_base_cur &: ~:cur1;
      in_base_cur ^: cur1;
    ]
  in

  let eval_cond ~mode ~pol ~a ~b ~sync8_hit =
    let pin_cur0 = mux a (bits_lsb i.pins_in) in
    let pin_prv0 = mux a (bits_lsb i.pins_prev) in
    let pin1_hit = mux pol [ ~:pin_cur0; pin_cur0; ~:pin_prv0 &: pin_cur0; pin_prv0 &: ~:pin_cur0 ] in
    let pin2_hit = mux pol pin2_cases in
    let int_hit =
      mux (select a 1 0)
        [ i.at_due;
          mux (select b 2 0) (bits_lsb i.evt);
          ~:(i.ser_busy);
          mux2 (bit pol 0) ~:(i.rx_full) ~:(i.tx_empty);
        ]
    in
    mux mode [ pin1_hit; pin2_hit; sync8_hit; int_hit ]
  in

  let arm_hit   = eval_cond ~mode:i.mode ~pol:i.pol ~a:i.src_a ~b:i.src_b ~sync8_hit:gnd in
  let bg_hit    = eval_cond ~mode:cfg_mode.value ~pol:cfg_pol.value ~a:cfg_a.value ~b:cfg_b.value ~sync8_hit in

  let arm_park  = ~:(active.value) &: i.arm &: ~:arm_hit in
  let arm_match = ~:(active.value) &: i.arm &: arm_hit in
  let bg_match  = active.value &: bg_hit in
  let bg_tmo    = active.value &: ~:bg_hit &: i.slot_en &: cfg_tmo_en.value &: tmo_le1 in
  let wake      = bg_match |: bg_tmo in
  let any_match = bg_match |: arm_match in

  let t_we         = (~:(active.value) &: i.arm) |: wake in
  let t_val        = bg_tmo in
  let tstamp_we    = any_match in
  let sync_tcmp_en = (bg_match &: cfg_sync.value) |: (arm_match &: i.sync_tcmp) in
  let evt_clr_en   =
    (bg_match &: (cfg_mode.value ==:. 3) &: (select cfg_a.value 1 0 ==:. 1) &: bit cfg_pol.value 0)
    |: (arm_match &: (i.mode ==:. 3) &: (select i.src_a 1 0 ==:. 1) &: bit i.pol 0)
  in
  let evt_clr_idx  = mux2 active.value (select cfg_b.value 2 0) (select i.src_b 2 0) in

  compile [
    when_ i.tmo_we [ tmo <-- i.tmo_din ];

    if_ arm_park [
      active     <-- vdd;
      cfg_mode   <-- i.mode;
      cfg_pol    <-- i.pol;
      cfg_a      <-- i.src_a;
      cfg_b      <-- i.src_b;
      cfg_tmo_en <-- i.tmo_en;
      cfg_sync   <-- i.sync_tcmp;
      tmo_rem    <-- tmo.value;
      sync8_div  <-- serdiv_eff;
    ] @@ elif active.value [
      when_ wake [ active <-- gnd ];

      when_ (~:bg_hit &: i.slot_en &: cfg_tmo_en.value &: ~:tmo_le1) [
        tmo_rem <-- tmo_rem.value -:. 1;
      ];

      when_ (cfg_mode.value ==:. 2) [
        if_ div_le1 [
          sync8_div <-- serdiv_eff;
        ] [
          sync8_div <-- sync8_div.value -:. 1;
        ];
      ];
    ] [];
  ];

  { O.
    tmo = tmo.value;
    active = active.value;
    arm_park;
    wake;
    t_we;
    t_val;
    tstamp_we;
    sync_tcmp_en;
    evt_clr_en;
    evt_clr_idx;
    sync8_shift;
    sync8_bit;
  }
