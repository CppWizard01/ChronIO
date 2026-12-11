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
    level   : 'a [@bits 3];
  }[@@deriving hardcaml]
end

let create (i : _ I.t) : _ O.t =
  let spec        = Reg_spec.create ~clock:i.clk ~clear:i.rst () in
  let spec_no_rst = Reg_spec.create ~clock:i.clk () in

  let rd_ptr = Variable.reg spec ~width:3 in
  let wr_ptr = Variable.reg spec ~width:3 in

  let mem = Array.init 4 ~f:(fun _ -> Variable.reg spec_no_rst ~width:16) in

  let level = wr_ptr.value -: rd_ptr.value in
  let empty = wr_ptr.value ==: rd_ptr.value in
  let full  = msb level in

  let do_push = i.push &: ~:full in
  let do_pop  = i.pop &: ~:empty in

  let rd_idx = select rd_ptr.value 1 0 in
  let wr_idx = select wr_ptr.value 1 0 in

  compile [
    when_ do_push [
      switch wr_idx
        (List.init 4 ~f:(fun k -> of_int ~width:2 k, [ mem.(k) <-- i.wr_data ]));
      wr_ptr <-- wr_ptr.value +:. 1;
    ];

    when_ do_pop [
      rd_ptr <-- rd_ptr.value +:. 1;
    ];
  ];

  let rd_data = mux2 empty (zero 16) (mux rd_idx (List.init 4 ~f:(fun k -> mem.(k).value))) in

{O. rd_data; empty; full; level}