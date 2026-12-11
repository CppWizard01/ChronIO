open Hardcaml
open Chronio_hw

let emit_alu () =
  let module C = Circuit.With_interface (Alu.I) (Alu.O) in
  Rtl.print Verilog (C.create_exn ~name:"chronio_alu" Alu.create)

let emit_decode () =
  let module C = Circuit.With_interface (Decode.I) (Decode.O) in
  Rtl.print Verilog (C.create_exn ~name:"chronio_decode" Decode.create)

let emit_branch () =
  let module C = Circuit.With_interface (Branch.I) (Branch.O) in
  Rtl.print Verilog (C.create_exn ~name:"chronio_branch" Branch.create)

let emit_top () =
  let module C = Circuit.With_interface (Tt_um_chronio.I) (Tt_um_chronio.O) in
  Stdio.print_endline "`default_nettype none";
  Stdio.print_endline "/* verilator lint_off COMBDLY */";
  Stdio.print_endline "/* verilator lint_off UNUSEDSIGNAL */";
  Stdio.print_endline "/* verilator lint_off CMPCONST */";
  Rtl.print Verilog (C.create_exn ~name:"tt_um_chronio" Tt_um_chronio.create);
  Stdio.print_endline "/* verilator lint_on CMPCONST */";
  Stdio.print_endline "/* verilator lint_on UNUSEDSIGNAL */";
  Stdio.print_endline "/* verilator lint_on COMBDLY */"

let () =
  let target = if Array.length Sys.argv > 1 then Sys.argv.(1) else "top" in
  match target with
  | "top" | "tt_um_chronio" -> emit_top ()
  | "alu" -> emit_alu ()
  | "decode" -> emit_decode ()
  | "branch" -> emit_branch ()
  | other ->
    Printf.eprintf "Unknown target: %s (expected: top | alu | decode | branch)\n" other;
    exit 1
