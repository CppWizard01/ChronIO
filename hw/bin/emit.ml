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

let () =
  let target = if Array.length Sys.argv > 1 then Sys.argv.(1) else "alu" in
  match target with
  | "alu" -> emit_alu ()
  | "decode" -> emit_decode ()
  | "branch" -> emit_branch ()
  | other ->
    Printf.eprintf "Unknown target: %s (expected: alu | decode | branch)\n" other;
    exit 1
