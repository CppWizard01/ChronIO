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

    osr_load       : 'a;
    osr_shift      : 'a;
    osr_load_data  : 'a [@bits 16];
    osr_apull      : 'a;
    osr_apull_data : 'a [@bits 16];

    isr_load      : 'a;
    isr_clear     : 'a;
    isr_shift     : 'a;
    isr_load_data : 'a [@bits 16];
    isr_in_data   : 'a [@bits 16];

    osr_cnt5 : 'a [@bits 5];
    isr_cnt5 : 'a [@bits 5];
  } [@@deriving hardcaml]
end

module O = struct
  type 'a t = {
    osr           : 'a [@bits 16];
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

  let osr_amt = select i.osr_cnt5 3 0 in
  let osr_s16 = bit i.osr_cnt5 4 in
  let isr_amt = select i.isr_cnt5 3 0 in
  let isr_s16 = bit i.isr_cnt5 4 in
  let isr_inv = zero 4 -: isr_amt in
  let isr_mask =
    concat_lsb (List.init 16 ~f:(fun k -> isr_s16 |: (isr_amt >:. k)))
  in

  let osr_src     = mux2 i.osr_apull i.osr_apull_data osr.value in
  let osr_cnt_src = mux2 i.osr_apull (zero 5) osr_cnt.value in

  let shift_dir ~msb_en ~amt ~s16 x =
    let x_in    = mux2 msb_en (reverse x) x in
    let shifted = mux2 s16 (zero 16) (log_shift srl x_in amt) in
    mux2 msb_en (reverse shifted) shifted
  in

  let osr_next = shift_dir ~msb_en:i.msb_first ~amt:osr_amt ~s16:osr_s16 osr_src in

  let isr_bits      = i.isr_in_data &: isr_mask in
  let isr_shifted   = shift_dir ~msb_en:i.isr_msb_first ~amt:isr_amt ~s16:isr_s16 isr.value in
  let isr_in_align  = mux2 isr_s16 isr_bits (log_shift sll isr_bits isr_inv) in
  let isr_next      = isr_shifted |: mux2 i.isr_msb_first isr_bits isr_in_align in
  let isr_cnt_next  = sat_add5 isr_cnt.value i.isr_cnt5 in
  let isr_next_full = msb isr_cnt_next in

  compile [
    if_ i.osr_shift [
      osr     <-- osr_next;
      osr_cnt <-- sat_add5 osr_cnt_src i.osr_cnt5;
    ] @@ elif i.osr_apull [
      osr     <-- i.osr_apull_data;
      osr_cnt <-- zero 5;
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
    isr = isr.value;
    isr_next;
    osr_empty;
    isr_full;
    isr_next_full;
  }
