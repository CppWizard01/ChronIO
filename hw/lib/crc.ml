open Base
open Hardcaml
open Signal
open Always

module I = struct
  type 'a t = {
    clk       : 'a;
    rst       : 'a;
    feed_en   : 'a;
    feed_data : 'a [@bits 16];
    feed_cnt  : 'a [@bits 5];

    crcl_we   : 'a;
    crch_we   : 'a;
    polyl_we  : 'a;
    polyh_we  : 'a;
    crcchk_we : 'a;
    sfr_din   : 'a [@bits 16];

    rst_en    : 'a;
    rst_zero  : 'a;
    chk_en    : 'a;
    eth_mode  : 'a;
  } [@@deriving hardcaml]
end

module O = struct
  type 'a t = {
    crcl       : 'a [@bits 16];
    crch       : 'a [@bits 16];
    polyl      : 'a [@bits 16];
    polyh      : 'a [@bits 16];
    crcchk     : 'a [@bits 16];
    crc_ok     : 'a;
    chk_result : 'a;
  } [@@deriving hardcaml]
end

let create (i : _ I.t) : _ O.t =
  let spec        = Reg_spec.create ~clock:i.clk ~clear:i.rst () in
  let spec_ff     = Reg_spec.override spec ~clear_to:(ones 32) in
  let spec_no_rst = Reg_spec.create ~clock:i.clk () in

  let crc    = Variable.reg spec_ff ~width:32 in
  let poly   = Variable.reg spec    ~width:32 in
  let crcchk = Variable.reg spec    ~width:16 in
  let crc_ok = Variable.reg spec    ~width:1 in
  let busy   = Variable.reg spec    ~width:1 in

  let hi_data   = Variable.reg spec_no_rst ~width:8 in
  let hi_cnt_m1 = Variable.reg spec_no_rst ~width:3 in

  let feed_gt8  = i.feed_cnt >:. 8 in
  let feed_m1   = select i.feed_cnt 2 0 -:. 1 in
  let step_idx  = mux2 busy.value hi_cnt_m1.value (mux2 feed_gt8 (of_int ~width:3 7) feed_m1) in
  let step_data = mux2 busy.value hi_data.value (select i.feed_data 7 0) in

  let crc_step c bit_in =
    let fb = bit c 0 ^: bit_in in
    (gnd @: select c 31 1) ^: mux2 fb poly.value (zero 32)
  in

  let steps_rev, _ =
    List.fold (List.range 0 8) ~init:([], crc.value) ~f:(fun (acc, cur) k ->
      let next = crc_step cur (bit step_data k) in
      next :: acc, next)
  in
  let stepped_crc = mux step_idx (List.rev steps_rev) in

  let eth_const  = of_int ~width:32 0xDEBB20E3 in
  let chk_result = mux2 i.eth_mode (crc.value ==: eth_const) (select crc.value 15 0 ==: crcchk.value) in

  compile [
    if_ busy.value [
      crc  <-- stepped_crc;
      busy <-- gnd;
    ] @@ elif i.rst_en [
      crc <-- mux2 i.rst_zero (zero 32) (ones 32);
    ] @@ elif i.feed_en [
      crc <-- stepped_crc;
      when_ feed_gt8 [
        busy      <-- vdd;
        hi_data   <-- select i.feed_data 15 8;
        hi_cnt_m1 <-- feed_m1;
      ];
    ] [
      crc <-- (
        mux2 i.crch_we i.sfr_din (select crc.value 31 16)
        @: mux2 i.crcl_we i.sfr_din (select crc.value 15 0)
      );
    ];

    poly <-- (
      mux2 i.polyh_we i.sfr_din (select poly.value 31 16)
      @: mux2 i.polyl_we i.sfr_din (select poly.value 15 0)
    );
    when_ i.crcchk_we [ crcchk <-- i.sfr_din ];
    when_ i.chk_en    [ crc_ok <-- chk_result ];
  ];

  { O.
    crcl       = select crc.value 15 0;
    crch       = select crc.value 31 16;
    polyl      = select poly.value 15 0;
    polyh      = select poly.value 31 16;
    crcchk     = crcchk.value;
    crc_ok     = crc_ok.value;
    chk_result;
  }
