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
  let spec_1      = Reg_spec.override spec ~clear_to:vdd in
  let spec_no_rst = Reg_spec.create ~clock:i.clk () in

  let rd_ptr  = Variable.reg spec   ~width:ptr_w in
  let wr_ptr  = Variable.reg spec   ~width:ptr_w in
  let empty_r = Variable.reg spec_1 ~width:1 in
  let full_r  = Variable.reg spec   ~width:1 in
  let head_r  = Variable.reg spec   ~width:16 in

  let mem = Array.init depth ~f:(fun _ -> Variable.reg spec_no_rst ~width:16) in

  let level = wr_ptr.value -: rd_ptr.value in
  let empty = empty_r.value in
  let full  = full_r.value in

  let do_push = i.push &: ~:full in
  let do_pop  = i.pop &: ~:empty in
  let at_1      = level ==:. 1 in
  let at_max_m1 = level ==:. (depth - 1) in

  let rd_idx      = select rd_ptr.value (idx_w - 1) 0 in
  let rd_idx_next = rd_idx +:. 1 in
  let wr_idx      = select wr_ptr.value (idx_w - 1) 0 in
  let next_mem    = mux rd_idx_next (List.init depth ~f:(fun k -> mem.(k).value)) in

  compile [
    when_ do_push [
      switch wr_idx
        (List.init depth ~f:(fun k -> of_int ~width:idx_w k, [ mem.(k) <-- i.wr_data ]));
      wr_ptr <-- wr_ptr.value +:. 1;
    ];

    when_ do_pop [
      rd_ptr <-- rd_ptr.value +:. 1;
    ];

    if_ (empty &: do_push) [
      head_r <-- i.wr_data;
    ] @@ elif do_pop [
      if_ at_1 [
        head_r <-- mux2 do_push i.wr_data (zero 16);
      ] [
        head_r <-- next_mem;
      ];
    ] [];

    empty_r <-- mux2 (do_push ^: do_pop) (do_pop &: at_1) empty_r.value;
    full_r  <-- mux2 (do_push ^: do_pop) (do_push &: at_max_m1) full_r.value;
  ];

  let rd_data = head_r.value in

{O. rd_data; empty; full; level = uresize level 4}
