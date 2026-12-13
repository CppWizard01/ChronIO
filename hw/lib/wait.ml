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

  let m = mux2 active.value cfg_mode.value i.mode in
  let p = mux2 active.value cfg_pol.value  i.pol in
  let a = mux2 active.value cfg_a.value    i.src_a in
  let b = mux2 active.value cfg_b.value    i.src_b in
  let s = mux2 active.value cfg_sync.value i.sync_tcmp in

  let tmo_le1     = select tmo_rem.value 15 1 ==:. 0 in
  let div_le1     = select sync8_div.value 15 1 ==:. 0 in
  let serdiv_hi0  = select i.serdiv 15 1 ==:. 0 in
  let serdiv_eff  = select i.serdiv 15 1 @: (bit i.serdiv 0 |: serdiv_hi0) in
  let sync8_shift = active.value &: (cfg_mode.value ==:. 2) &: div_le1 in

  let pin_idx    = mux2 (m ==:. 0) a i.in_base in
  let p1         = i.in_base +:. 1 in
  let cur0       = mux pin_idx (bits_lsb i.pins_in) in
  let prv0       = mux pin_idx (bits_lsb i.pins_prev) in
  let cur1       = mux p1 (bits_lsb i.pins_in) in
  let sync8_bit  = cur0 in
  let sync8_byte = mux2 sync8_shift (select i.isr_lo 6 0 @: sync8_bit) i.isr_lo in

  let pin1_hit = mux p [ ~:cur0; cur0; ~:prv0 &: cur0; prv0 &: ~:cur0 ] in
  let pin2_hit =
    mux p
      [ cur1 &: prv0 &: ~:cur0;
        cur1 &: ~:prv0 &: cur0;
        ~:cur0 &: ~:cur1;
        cur0 ^: cur1;
      ]
  in
  let sync8_hit = active.value &: (sync8_byte ==: (b @: a)) in
  let int_hit =
    mux (select a 1 0)
      [ i.at_due;
        mux (select b 2 0) (bits_lsb i.evt);
        ~:(i.ser_busy);
        mux2 (bit p 0) ~:(i.rx_full) ~:(i.tx_empty);
      ]
  in
  let cond_hit = mux m [ pin1_hit; pin2_hit; sync8_hit; int_hit ] in

  let arm_park  = ~:(active.value) &: i.arm &: ~:cond_hit in
  let bg_match  = active.value &: cond_hit in
  let bg_tmo    = active.value &: ~:cond_hit &: i.slot_en &: cfg_tmo_en.value &: tmo_le1 in
  let wake      = bg_match |: bg_tmo in
  let any_match = (active.value |: i.arm) &: cond_hit in

  let t_we         = (~:(active.value) &: i.arm) |: wake in
  let t_val        = bg_tmo in
  let tstamp_we    = any_match in
  let sync_tcmp_en = any_match &: s in
  let evt_clr_en   = any_match &: (m ==:. 3) &: (select a 1 0 ==:. 1) &: bit p 0 in
  let evt_clr_idx  = select b 2 0 in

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

      when_ (~:cond_hit &: i.slot_en &: cfg_tmo_en.value &: ~:tmo_le1) [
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
