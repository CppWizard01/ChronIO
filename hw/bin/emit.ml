open Hardcaml
open Chronio_hw

let () =
  let module C = Circuit.With_interface (Alu.I) (Alu.O) in
  let circuit = C.create_exn ~name:"chronio_alu" Alu.create in
  Rtl.print Verilog circuit