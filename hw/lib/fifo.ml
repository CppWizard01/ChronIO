open Base
open Hardcaml
open Signal
open Always

module I = struct
  type 'a t = {
    clk     : 'a;
    rst     : 'a;
    push    : 'a;
    wr_data : 'a [@bits 16];
    pop     : 'a;
  } [@@deriving hardcaml]
end

module O = struct
  type 'a t = {
    rd_data : 'a [@bits 16];
    empty   : 'a;
    full    : 'a;
    level   : 'a [@bits 4];
  }[@@deriving hardcaml]
end

let create ?(depth = 4) (i : _ I.t) : _ O.t =
  let idx_w = Int.ceil_log2 depth in
  let ptr_w = idx_w + 1 in
  let spec        = Reg_spec.create ~clock:i.clk ~clear:i.rst () in
  let spec_no_rst = Reg_spec.create ~clock:i.clk () in

  let rd_ptr = Variable.reg spec ~width:ptr_w in
  let wr_ptr = Variable.reg spec ~width:ptr_w in

  let mem = Array.init depth ~f:(fun _ -> Variable.reg spec_no_rst ~width:16) in

  let level = wr_ptr.value -: rd_ptr.value in
  let empty = wr_ptr.value ==: rd_ptr.value in
  let full  = msb level in

  let do_push = i.push &: ~:full in
  let do_pop  = i.pop &: ~:empty in

  let rd_idx = select rd_ptr.value (idx_w - 1) 0 in
  let wr_idx = select wr_ptr.value (idx_w - 1) 0 in

  compile [
    when_ do_push [
      switch wr_idx
        (List.init depth ~f:(fun k -> of_int ~width:idx_w k, [ mem.(k) <-- i.wr_data ]));
      wr_ptr <-- wr_ptr.value +:. 1;
    ];

    when_ do_pop [
      rd_ptr <-- rd_ptr.value +:. 1;
    ];
  ];

  let rd_data = mux2 empty (zero 16) (mux rd_idx (List.init depth ~f:(fun k -> mem.(k).value))) in

{O. rd_data; empty; full; level = uresize level 4}
