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

    crc_lo_we  : 'a;
    crc_hi_we  : 'a;

    poly_lo_we : 'a;
    poly_hi_we : 'a;

    exp_lo_we  : 'a;
    exp_hi_we  : 'a;
    
    sfr_din    : 'a [@bits 16];

    rst_en   : 'a;
    rst_zero : 'a;
    chk_en   : 'a;
    crc32    : 'a;
  } [@@deriving hardcaml]
end

module O = struct
  type 'a t = {
    crc_lo    : 'a [@bits 16];
    crc_hi    : 'a [@bits 16];

    poly_lo   : 'a [@bits 16];
    poly_hi   : 'a [@bits 16];

    exp_lo    : 'a [@bits 16];
    exp_hi    : 'a [@bits 16];

    crc_ok    : 'a;
    crc_match : 'a;
  } [@@deriving hardcaml]
end

let create (i : _ I.t) : _ O.t =
  let spec        = Reg_spec.create ~clock:i.clk ~clear:i.rst () in
  let spec_ones   = Reg_spec.override spec ~clear_to:(ones 32) in
  let spec_no_rst = Reg_spec.create ~clock:i.clk () in

  let crc    = Variable.reg spec_ones ~width:32 in
  let poly   = Variable.reg spec      ~width:32 in
  let exp_lo = Variable.reg spec      ~width:16 in
  let exp_hi = Variable.reg spec      ~width:16 in
  let crc_ok = Variable.reg spec      ~width:1 in
  let busy   = Variable.reg spec      ~width:1 in

  let data_buf  = Variable.reg spec_no_rst ~width:16 in
  let bits_left = Variable.reg spec_no_rst ~width:5 in

  let gt8         = bits_left.value >:. 8 in
  let ge8         = bit bits_left.value 4 |: bit bits_left.value 3 in
  let step_lo_idx = select bits_left.value 2 0 -:. 1 in
  let data_mask   = concat_lsb (List.init 8 ~f:(fun k -> bits_left.value >:. k)) in
  let crc_pre     =
    select crc.value 31 8
    @: (select crc.value 7 0 ^: (select data_buf.value 7 0 &: data_mask))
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
  let stepped_crc = mux2 ge8 (List.nth_exn steps 7) step_lo in

  let rst_init  = mux2 i.rst_zero (zero 32) (mux2 i.crc32 (ones 32) (zero 16 @: ones 16)) in
  let crc_match = mux2 i.crc32 (crc.value ==: (exp_hi.value @: exp_lo.value)) (select crc.value 15 0 ==: exp_lo.value) in

  compile [
    if_ busy.value [
      crc <-- stepped_crc;
      if_ gt8 [
        data_buf  <-- (zero 8 @: select data_buf.value 15 8);
        bits_left <-- (bits_left.value -:. 8);
      ] [
        busy <-- gnd;
      ];
    ]

    @@ elif i.rst_en [
      crc <-- rst_init;
    ]

    @@ elif i.feed_en [
      busy      <-- vdd;
      data_buf  <-- i.feed_data;
      bits_left <-- i.feed_cnt;
    ]

    [
      crc <-- (
        mux2 i.crc_hi_we i.sfr_din (select crc.value 31 16)
        @: mux2 i.crc_lo_we i.sfr_din (select crc.value 15 0)
      );
    ];

    poly <-- (
      mux2 i.poly_hi_we i.sfr_din (select poly.value 31 16)
      @: mux2 i.poly_lo_we i.sfr_din (select poly.value 15 0)
    );
    when_ i.exp_lo_we [ exp_lo <-- i.sfr_din ];
    when_ i.exp_hi_we [ exp_hi <-- i.sfr_din ];
    when_ i.chk_en    [ crc_ok <-- crc_match ];
  ];

  { O.
    crc_lo    = select crc.value 15 0;
    crc_hi    = select crc.value 31 16;
    poly_lo   = select poly.value 15 0;
    poly_hi   = select poly.value 31 16;
    exp_lo    = exp_lo.value;
    exp_hi    = exp_hi.value;
    crc_ok    = crc_ok.value;
    crc_match;
  }
