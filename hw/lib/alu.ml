open Base
open Hardcaml
open Signal

module I = struct
  type 'a t = {
    fn  : 'a [@bits 4];
    a   : 'a [@bits 16];
    b   : 'a [@bits 16];
    cin : 'a;
  } [@@deriving hardcaml]
end

module O = struct
  type 'a t = {
    y    : 'a [@bits 16];
    z    : 'a;
    cout : 'a;
    we   : 'a;
  } [@@deriving hardcaml]
end

let create (i : _ I.t) : _ O.t = 
  let open Chronio_isa.Alu_op in
  let is op = i.fn ==: Chronio_isa.Alu_op.to_signal op in

  (* ADD ADC SUB SBC CMP : 5*)

  let is_sub = is SUB |: is SBC |: is CMP in
  let use_c = is ADC |: is SBC in

  let b_eff = mux2 is_sub ~:(i.b) (i.b) in
    
  let c_eff = is_sub ^: (use_c &: i.cin) in

  let ap = gnd @: i.a in
  let bp = gnd @: b_eff in
  let cp = zero 16 @: c_eff in

  let sum17 = ap +: bp +: cp in
  let addr_y = select sum17 15 0 in
  let addr_c = is_sub ^: bit sum17 16 in

  (* AND OR XOR TST BREV PAR : 6*)

  let and_y = i.a &: i.b in
  let or_y  = i.a |: i.b in
  let xor_y = i.a ^: i.b in

  let par_y = (zero 15) @: (tree ~arity:2 ~f:(reduce ~f:( ^: )) (bits_lsb i.a)) in

  let lsb_a   = select i.a 7 0 in
  let brev8_y = (zero 8) @: (bits_lsb lsb_a |> concat_msb) in

  (* SHL SHR ASR ROL ROR : 5*)

  let bitrev s = bits_lsb s |> concat_msb in

  let sh_amt = select i.b 3 0 in

  let is_left = is SHL |: is ROL in
  let is_rot  = is ROL |: is ROR in
  let is_asr  = is ASR in

  let fill_bit = mux2 is_asr (msb i.a) gnd in

  let shift_stage x ~sel ~amt ~is_rot ~fill =
    let upper   = mux2 is_rot (select x (amt - 1) 0) (repeat fill amt) in
    let shifted = upper @: select x 15 amt in
  mux2 sel shifted x in

  let s0 = mux2 is_left (bitrev i.a) i.a in

  let s1 = shift_stage s0 ~sel:(select sh_amt 0 0) ~amt:1 ~is_rot ~fill:fill_bit in
  let s2 = shift_stage s1 ~sel:(select sh_amt 1 1) ~amt:2 ~is_rot ~fill:fill_bit in
  let s3 = shift_stage s2 ~sel:(select sh_amt 2 2) ~amt:4 ~is_rot ~fill:fill_bit in
  let s4 = shift_stage s3 ~sel:(select sh_amt 3 3) ~amt:8 ~is_rot ~fill:fill_bit in

  let shift_y = mux2 is_left (bitrev s4) s4 in

  (* Assigning Values *)

  let y =  mux i.fn [
    addr_y; addr_y; addr_y; addr_y;
    and_y; or_y; xor_y;
    shift_y; shift_y; shift_y; shift_y; shift_y;
    addr_y ; and_y;
    par_y; brev8_y 
  ] in

  let upd_c = (select i.fn 3 2 ==:. 0) |: (is CMP) in
  let cout = mux2 upd_c addr_c i.cin in

  let z = (y ==:. 0) in
  let we = (select i.fn 3 1) <>:. 0b110 in

{ O.y; z; cout; we}