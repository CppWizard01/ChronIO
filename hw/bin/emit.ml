open Hardcaml
open Chronio_hw

let emit_alu () =
  let module C = Circuit.With_interface (Alu.I) (Alu.O) in
  Rtl.print Verilog (C.create_exn ~name:"chronio_alu" Alu.create)

let emit_decode () =
  let module C = Circuit.With_interface (Decode.I) (Decode.O) in
  Rtl.print Verilog (C.create_exn ~name:"chronio_decode" Decode.create)

let emit_jump () =
  let module C = Circuit.With_interface (Jump.I) (Jump.O) in
  Rtl.print Verilog (C.create_exn ~name:"chronio_jump" Jump.create)

let emit_crc () =
  let module C = Circuit.With_interface (Crc.I) (Crc.O) in
  Rtl.print Verilog (C.create_exn ~name:"chronio_crc" Crc.create)

let emit_host_spi () =
  let module C = Circuit.With_interface (Host_spi.I) (Host_spi.O) in
  Rtl.print Verilog (C.create_exn ~name:"chronio_host_spi" Host_spi.create)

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
  | "jump" -> emit_jump ()
  | "crc" -> emit_crc ()
  | "host_spi" -> emit_host_spi ()
  | other ->
    Printf.eprintf "Unknown target: %s (expected: top | alu | decode | jump | crc | host_spi)\n" other;
    exit 1
