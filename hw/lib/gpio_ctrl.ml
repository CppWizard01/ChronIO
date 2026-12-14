open Base
open Hardcaml
open Signal

module I = struct
  type 'a t = {
    clk : 'a;
    rst : 'a;

    ui_in    : 'a [@bits 8];
    uio_in   : 'a [@bits 8];
    lane_out : 'a list [@length 4] [@bits 16];  (* PINS per lane *)
    lane_dir : 'a list [@length 4] [@bits 16];  (* PINDIRS per lane *)

    spi_miso    : 'a;
    spi_miso_oe : 'a;
    host_irq    : 'a;
  } [@@deriving hardcaml]
end

module O = struct
  type 'a t = {
    pins_in   : 'a [@bits 16];
    pins_prev : 'a [@bits 16];

    uo_out  : 'a [@bits 8];
    uio_out : 'a [@bits 8];
    uio_oe  : 'a [@bits 8];
  } [@@deriving hardcaml]
end

let create (i : _ I.t) : _ O.t =
  let spec = Reg_spec.create ~clock:i.clk ~clear:i.rst () in

  let pins_async     = i.uio_in @: i.ui_in in
  let pins_sync_ff1  = reg spec pins_async in
  let pins_sync      = reg spec pins_sync_ff1 in
  let pins_sync_prev = reg spec pins_sync in

  let decode_lane pin_vals pin_modes =
    let lane_uo   = select pin_vals 7 0 in
    let uio_val   = select pin_vals 15 8 in
    let is_output = select pin_modes 7 0 in
    let is_od     = select pin_modes 15 8 in

    let uio_oe  = is_output &: (~:is_od |: ~:uio_val) in
    let uio_out = uio_val &: ~:is_od &: is_output in

    lane_uo, uio_out, uio_oe
  in

  let lane_outputs =
    List.map2_exn i.lane_out i.lane_dir ~f:decode_lane
  in

  let uo_merged =
    reduce ~f:( |: ) (List.map lane_outputs ~f:(fun (x, _, _) -> x)) in
  let uio_out_merged =
    reduce ~f:( |: ) (List.map lane_outputs ~f:(fun (_, x, _) -> x)) in
  let uio_oe_merged =
    reduce ~f:( |: ) (List.map lane_outputs ~f:(fun (_, _, x) -> x)) in

  let uo_next =
    select uo_merged 7 2
    @: (bit uo_merged 1 |: i.host_irq)
    @: mux2 i.spi_miso_oe i.spi_miso (bit uo_merged 0)
  in

  let uo_out  = reg spec uo_next in
  let uio_out = reg spec uio_out_merged in
  let uio_oe  = reg spec uio_oe_merged in

  { O.
    pins_in   = pins_sync;
    pins_prev = pins_sync_prev;
    uo_out;
    uio_out;
    uio_oe;
  }
