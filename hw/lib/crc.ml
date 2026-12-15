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

    crcl_we    : 'a;
    crch_we    : 'a;
    polyl_we   : 'a;
    polyh_we   : 'a;
    crcchkl_we : 'a;
    crcchkh_we : 'a;
    sfr_din    : 'a [@bits 16];

    rst_en   : 'a;
    rst_zero : 'a;
    chk_en   : 'a;
    crc32    : 'a;
  } [@@deriving hardcaml]
end

module O = struct
  type 'a t = {
    crcl       : 'a [@bits 16];
    crch       : 'a [@bits 16];
    polyl      : 'a [@bits 16];
    polyh      : 'a [@bits 16];
    crcchkl    : 'a [@bits 16];
    crcchkh    : 'a [@bits 16];
    crc_ok     : 'a;
    chk_result : 'a;
  } [@@deriving hardcaml]
end

let create (i : _ I.t) : _ O.t =
  let spec        = Reg_spec.create ~clock:i.clk ~clear:i.rst () in
  let spec_ff     = Reg_spec.override spec ~clear_to:(ones 32) in
  let spec_no_rst = Reg_spec.create ~clock:i.clk () in

  let crc     = Variable.reg spec_ff ~width:32 in
  let poly    = Variable.reg spec    ~width:32 in
  let crcchkl = Variable.reg spec    ~width:16 in
  let crcchkh = Variable.reg spec    ~width:16 in
  let crc_ok  = Variable.reg spec    ~width:1 in
  let busy    = Variable.reg spec    ~width:1 in

  let rem_data = Variable.reg spec_no_rst ~width:16 in
  let rem_cnt  = Variable.reg spec_no_rst ~width:5 in

  let rem_gt8     = rem_cnt.value >:. 8 in
  let rem_ge8     = bit rem_cnt.value 4 |: bit rem_cnt.value 3 in
  let step_lo_idx = select rem_cnt.value 2 0 -:. 1 in
  let data_mask   = concat_lsb (List.init 8 ~f:(fun k -> rem_cnt.value >:. k)) in
  let crc_pre     =
    select crc.value 31 8
    @: (select crc.value 7 0 ^: (select rem_data.value 7 0 &: data_mask))
  in

  let crc_step c =
    let fb = bit c 0 in
    (gnd @: select c 31 1) ^: mux2 fb poly.value (zero 32)
  in

  let steps_rev, _ =
    List.fold (List.range 0 8) ~init:([], crc_pre) ~f:(fun (acc, cur) _ ->
      let next = crc_step cur in
      next :: acc, next)
  in
  let steps       = List.rev steps_rev in
  let step_lo     = mux step_lo_idx (List.take steps 7) in
  let stepped_crc = mux2 rem_ge8 (List.nth_exn steps 7) step_lo in

  let rst_init   = mux2 i.rst_zero (zero 32) (mux2 i.crc32 (ones 32) (zero 16 @: ones 16)) in
  let chk_result = mux2 i.crc32 (crc.value ==: (crcchkh.value @: crcchkl.value)) (select crc.value 15 0 ==: crcchkl.value) in

  compile [
    if_ busy.value [
      crc <-- stepped_crc;
      if_ rem_gt8 [
        rem_data <-- (zero 8 @: select rem_data.value 15 8);
        rem_cnt  <-- (rem_cnt.value -:. 8);
      ] [
        busy <-- gnd;
      ];
    ] 
    
    @@ elif i.rst_en [
      crc <-- rst_init;
    ] 
    
    @@ elif i.feed_en [
      busy     <-- vdd;
      rem_data <-- i.feed_data;
      rem_cnt  <-- i.feed_cnt;
    ] 
    
    [
      crc <-- (
        mux2 i.crch_we i.sfr_din (select crc.value 31 16)
        @: mux2 i.crcl_we i.sfr_din (select crc.value 15 0)
      );
    ];

    poly <-- (
      mux2 i.polyh_we i.sfr_din (select poly.value 31 16)
      @: mux2 i.polyl_we i.sfr_din (select poly.value 15 0)
    );
    when_ i.crcchkl_we [ crcchkl <-- i.sfr_din ];
    when_ i.crcchkh_we [ crcchkh <-- i.sfr_din ];
    when_ i.chk_en     [ crc_ok  <-- chk_result ];
  ];

  { O.
    crcl       = select crc.value 15 0;
    crch       = select crc.value 31 16;
    polyl      = select poly.value 15 0;
    polyh      = select poly.value 31 16;
    crcchkl    = crcchkl.value;
    crcchkh    = crcchkh.value;
    crc_ok     = crc_ok.value;
    chk_result;
  }
