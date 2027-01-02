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

let emit_fifo () =
  let module C = Circuit.With_interface (Fifo.I) (Fifo.O) in
  Rtl.print Verilog (C.create_exn ~name:"chronio_fifo" (Fifo.create ~depth:8))

let emit_timebase_global () =
  let open Signal in
  let i : _ Timebase.Global.I.t = {
    clk          = input "clk" 1;
    rst          = input "rst" 1;
    evt_set      = input "evt_set" 1;
    evt_clr      = input "evt_clr" 1;
    evt_clr_mask = input "evt_clr_mask" 8;
    evt_idx      = input "evt_idx" 3;
    evt_we       = input "evt_we" 1;
    evt_din      = input "evt_din" 8;
  } in
  let o = Timebase.Global.create i in
  Rtl.print Verilog (Circuit.create_exn ~name:"chronio_timebase_global" [
    output "time_val" o.time;
    output "evt" o.evt;
  ])

let emit_timebase_port () =
  let open Signal in
  let i : _ Timebase.Port.I.t = {
    clk         = input "clk" 1;
    rst         = input "rst" 1;
    time        = input "time_val" 16;
    req         = input "req" 1;
    req_blk     = input "req_blk" 1;
    req_dir     = input "req_dir" 1;
    req_mask    = input "req_mask" 16;
    req_val     = input "req_val" 16;
    tcmp_we     = input "tcmp_we" 1;
    tcmp_din    = input "tcmp_din" 16;
    sync_en     = input "sync_en" 1;
    sync_offset = input "sync_offset" 15;
    sync_tcmp   = input "sync_tcmp" 1;
    tstamp_we   = input "tstamp_we" 1;
    tper_we     = input "tper_we" 1;
    tper_din    = input "tper_din" 16;
  } in
  let o = Timebase.Port.create i in
  Rtl.print Verilog (Circuit.create_exn ~name:"chronio_timebase_port" [
    output "tcmp"    o.tcmp;
    output "tper"    o.tper;
    output "tstamp"  o.tstamp;
    output "at_due"  o.at_due;
    output "at_late" o.at_late;
    output "at_busy" o.at_busy;
    output "at_fire" o.at_fire;
    output "at_wake" o.at_wake;
    output "at_dir"  o.at_dir;
    output "at_mask" o.at_mask;
    output "at_val"  o.at_val;
  ])

let emit_shift () =
  let module C = Circuit.With_interface (Shift.I) (Shift.O) in
  Rtl.print Verilog (C.create_exn ~name:"chronio_shift" Shift.create)

let emit_wait () =
  let module C = Circuit.With_interface (Wait.I) (Wait.O) in
  Rtl.print Verilog (C.create_exn ~name:"chronio_wait" Wait.create)

let emit_line_codec () =
  let module C = Circuit.With_interface (Line_codec.I) (Line_codec.O) in
  Rtl.print Verilog (C.create_exn ~name:"chronio_line_codec" Line_codec.create)

let emit_regfile () =
  let module C = Circuit.With_interface (Regfile.I) (Regfile.O) in
  Rtl.print Verilog (C.create_exn ~name:"chronio_regfile" Regfile.create)

let emit_ctx () =
  let module C = Circuit.With_interface (Ctx.I) (Ctx.O) in
  Rtl.print Verilog (C.create_exn ~name:"chronio_ctx" Ctx.create)

let emit_gpio_ctrl () =
  let open Signal in
  let i : _ Gpio_ctrl.I.t = {
    clk         = input "clk" 1;
    rst         = input "rst" 1;
    ui_in       = input "ui_in" 8;
    uio_in      = input "uio_in" 8;
    lane_out    = [ input "lane_out_0" 16; input "lane_out_1" 16; input "lane_out_2" 16; input "lane_out_3" 16 ];
    lane_dir    = [ input "lane_dir_0" 16; input "lane_dir_1" 16; input "lane_dir_2" 16; input "lane_dir_3" 16 ];
    spi_miso    = input "spi_miso" 1;
    spi_miso_oe = input "spi_miso_oe" 1;
    host_irq    = input "host_irq" 1;
  } in
  let o = Gpio_ctrl.create i in
  Rtl.print Verilog (Circuit.create_exn ~name:"chronio_gpio_ctrl" [
    output "pins_in"   o.pins_in;
    output "pins_prev" o.pins_prev;
    output "uo_out"    o.uo_out;
    output "uio_out"   o.uio_out;
    output "uio_oe"    o.uio_oe;
  ])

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
  | "fifo" -> emit_fifo ()
  | "timebase_global" -> emit_timebase_global ()
  | "timebase_port" -> emit_timebase_port ()
  | "shift" -> emit_shift ()
  | "wait" -> emit_wait ()
  | "line_codec" -> emit_line_codec ()
  | "regfile" -> emit_regfile ()
  | "ctx" -> emit_ctx ()
  | "gpio_ctrl" -> emit_gpio_ctrl ()
  | other ->
    Printf.eprintf
      "Unknown target: %s (expected: top | alu | decode | jump | crc | host_spi | fifo | timebase_global | timebase_port | shift | wait | line_codec | regfile | ctx | gpio_ctrl)\n"
      other;
    exit 1
