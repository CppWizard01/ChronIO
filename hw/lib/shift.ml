open Base
open Hardcaml
open Signal
open Always

module I = struct
  type 'a t = {
    clk           : 'a;
    rst           : 'a;

    osr_msb_first : 'a;
    isr_msb_first : 'a;

    osr_load      : 'a;
    osr_load_data : 'a [@bits 16];

    osr_autopull      : 'a;
    osr_autopull_data : 'a [@bits 16];

    osr_shift : 'a;
   
    isr_load      : 'a;
    isr_load_data : 'a [@bits 16];

    isr_clear : 'a;
    isr_shift : 'a;
    
    isr_in_data : 'a [@bits 16];

    osr_cnt : 'a [@bits 5];
    isr_cnt : 'a [@bits 5];
  } [@@deriving hardcaml]
end

module O = struct
  type 'a t = {
    osr : 'a [@bits 16];
    isr : 'a [@bits 16];

    isr_next : 'a [@bits 16];
    isr_next_full : 'a;
    osr_empty : 'a;
    isr_full : 'a;
    
  } [@@deriving hardcaml]
end

let add_sat a b =
  let sum = (gnd @: a) +: (gnd @: b) in
  let sat = bit sum 5 |: bit sum 4 in
  sat @: ((select sum 3 0) &: ~:(repeat sat 4))

let create (i : _ I.t) : _ O.t =
  let spec    = Reg_spec.create ~clock:i.clk ~clear:i.rst () in
  let spec_16 = Reg_spec.override spec ~clear_to:(of_int ~width:5 16) in

  let osr = Variable.reg spec ~width:16 in
  let isr = Variable.reg spec ~width:16 in

  let osr_used   = Variable.reg spec_16 ~width:5 in
  let isr_filled = Variable.reg spec ~width:5 in

  let osr_empty = msb osr_used.value in
  let isr_full  = msb isr_filled.value in

  let osr_sh_amt = select i.osr_cnt 3 0 in
  let osr_sh_all = bit i.osr_cnt 4 in

  let isr_sh_amt = select i.isr_cnt 3 0 in
  let isr_sh_all = bit i.isr_cnt 4 in

  let sh_left = zero 4 -: isr_sh_amt in
  let isr_mask =
    concat_lsb (List.init 16 ~f:(fun k -> isr_sh_all |: (isr_sh_amt >:. k)))
  in

  let osr_src      = mux2 i.osr_autopull i.osr_autopull_data osr.value in
  let osr_used_src = mux2 i.osr_autopull (zero 5) osr_used.value in

  let sh_msb ~msb_en ~sh_amt ~sh_all x =
    let x_in    = mux2 msb_en (reverse x) x in
    let shifted = mux2 sh_all (zero 16) (log_shift srl x_in sh_amt) in
    mux2 msb_en (reverse shifted) shifted
  in

  let osr_next =
    sh_msb ~msb_en:i.osr_msb_first ~sh_amt:osr_sh_amt ~sh_all:osr_sh_all osr_src
  in

  let isr_bits        = i.isr_in_data &: isr_mask in
  let isr_shifted     = sh_msb ~msb_en:i.isr_msb_first ~sh_amt:isr_sh_amt ~sh_all:isr_sh_all isr.value in
  let isr_in_align    = mux2 isr_sh_all isr_bits (log_shift sll isr_bits sh_left) in
  let isr_next        = isr_shifted |: mux2 i.isr_msb_first isr_bits isr_in_align in
  let isr_filled_next = add_sat isr_filled.value i.isr_cnt in
  let isr_next_full   = msb isr_filled_next in

  compile [
    if_ i.osr_shift [
      osr      <-- osr_next;
      osr_used <-- add_sat osr_used_src i.osr_cnt;
    ] 
    @@ elif i.osr_autopull [
      osr      <-- i.osr_autopull_data;
      osr_used <-- zero 5;
    ] 
    @@ elif i.osr_load [
      osr      <-- i.osr_load_data;
      osr_used <-- zero 5;
    ] 
    [];

    if_ i.isr_clear [
      isr        <-- zero 16;
      isr_filled <-- zero 5;
    ] 
    @@ elif i.isr_load [
      isr        <-- i.isr_load_data;
      isr_filled <-- zero 5;
    ] 
    @@ elif i.isr_shift [
      isr        <-- isr_next;
      isr_filled <-- isr_filled_next;
    ] 
    [];
  ];

  { O.
    osr = osr.value;
    isr = isr.value;
    isr_next;
    osr_empty;
    isr_full;
    isr_next_full;
  }
