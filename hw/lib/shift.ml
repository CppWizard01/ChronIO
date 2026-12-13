open Base
open Hardcaml
open Signal
open Always

module I = struct
  type 'a t = {
    clk           : 'a;
    rst           : 'a;
    msb_first     : 'a;
    isr_msb_first : 'a;

    osr_load      : 'a;
    osr_shift     : 'a;
    osr_load_data : 'a [@bits 16];

    isr_load      : 'a;
    isr_clear     : 'a;
    isr_shift     : 'a;
    isr_load_data : 'a [@bits 16];
    isr_in_data   : 'a [@bits 16];

    cnt5 : 'a [@bits 5];
  } [@@deriving hardcaml]
end

module O = struct
  type 'a t = {
    osr           : 'a [@bits 16];
    osr_out_data  : 'a [@bits 16];
    isr           : 'a [@bits 16];
    isr_next      : 'a [@bits 16];

    osr_empty     : 'a;
    isr_full      : 'a;
    isr_next_full : 'a;
  } [@@deriving hardcaml]
end

let sat_add5 a b =
  let sum = (gnd @: a) +: (gnd @: b) in
  let sat = bit sum 5 |: bit sum 4 in
  sat @: (select sum 3 0 &: ~:(repeat sat 4))

let create (i : _ I.t) : _ O.t =
  let spec    = Reg_spec.create ~clock:i.clk ~clear:i.rst () in
  let spec_16 = Reg_spec.override spec ~clear_to:(of_int ~width:5 16) in

  let osr     = Variable.reg spec ~width:16 in
  let osr_cnt = Variable.reg spec_16 ~width:5 in
  let isr     = Variable.reg spec ~width:16 in
  let isr_cnt = Variable.reg spec ~width:5 in

  let osr_empty = msb osr_cnt.value in
  let isr_full  = msb isr_cnt.value in

  let shift_amt = select i.cnt5 3 0 in
  let shift16   = bit i.cnt5 4 in
  let inv_shift = zero 4 -: shift_amt in

  let mask =
    concat_lsb (List.init 16 ~f:(fun k -> shift16 |: (shift_amt >:. k)))
  in

  let osr_src     = mux2 i.osr_load i.osr_load_data osr.value in
  let osr_cnt_src = mux2 i.osr_load (zero 5) osr_cnt.value in

  let shift_dir ~msb_en x =
    let x_in    = mux2 msb_en (reverse x) x in
    let shifted = mux2 shift16 (zero 16) (log_shift srl x_in shift_amt) in
    mux2 msb_en (reverse shifted) shifted
  in

  let osr_out_lsb  = osr_src &: mask in
  let osr_out_msb  = mux2 shift16 osr_src (log_shift srl osr_src inv_shift) in
  let osr_out_data = mux2 i.msb_first osr_out_msb osr_out_lsb in
  let osr_next     = shift_dir ~msb_en:i.msb_first osr_src in

  let isr_bits      = i.isr_in_data &: mask in
  let isr_shifted   = shift_dir ~msb_en:i.isr_msb_first isr.value in
  let isr_in_align  = mux2 shift16 isr_bits (log_shift sll isr_bits inv_shift) in
  let isr_next      = isr_shifted |: mux2 i.isr_msb_first isr_bits isr_in_align in
  let isr_cnt_next  = sat_add5 isr_cnt.value i.cnt5 in
  let isr_next_full = msb isr_cnt_next in

  compile [
    if_ i.osr_shift [
      osr     <-- osr_next;
      osr_cnt <-- sat_add5 osr_cnt_src i.cnt5;
    ] @@ elif i.osr_load [
      osr     <-- i.osr_load_data;
      osr_cnt <-- zero 5;
    ] [];

    if_ i.isr_clear [
      isr     <-- zero 16;
      isr_cnt <-- zero 5;
    ] @@ elif i.isr_load [
      isr     <-- i.isr_load_data;
      isr_cnt <-- zero 5;
    ] @@ elif i.isr_shift [
      isr     <-- isr_next;
      isr_cnt <-- isr_cnt_next;
    ] [];
  ];

  { O.
    osr = osr.value;
    osr_out_data;
    isr = isr.value;
    isr_next;
    osr_empty;
    isr_full;
    isr_next_full;
  }