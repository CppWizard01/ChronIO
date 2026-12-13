open Base
open Hardcaml
open Signal

module I = struct
  type 'a t = {
    clk : 'a;
    rst : 'a;

    ui_in    : 'a [@bits 8];
    uio_in   : 'a [@bits 8];
    lane_out : 'a list [@length 4] [@bits 16];
    lane_dir : 'a list [@length 4] [@bits 16];

    spi_miso    : 'a;
    spi_miso_oe : 'a;
    host_irq    : 'a;
  } [@@deriving hardcaml]
end

module O = struct
  type 'a t = {
    pins_in   : 'a [@bits 16];
    pins_prev : 'a [@bits 16];

    uo_out : 'a [@bits 8];
    uio_out: 'a [@bits 8];
    uio_oe : 'a [@bits 8];
  } [@@deriving hardcaml]
end

let create (i : _ I.t) : _ O.t =
  let spec = Reg_spec.create ~clock:i.clk ~clear:i.rst () in
  
  let raw_in    = i.uio_in @: i.ui_in in
  let sync1     = reg spec raw_in in
  let pins_in   = reg spec sync1 in
  let pins_prev = reg spec pins_in in

  let lane_outputs =
    List.map2_exn i.lane_out i.lane_dir ~f:(fun l_out l_dir ->
      let l_uo    = select l_out 7 0 in
      let b_val   = select l_out 15 8 in
      let b_dir   = select l_dir 7 0 in
      let b_od    = select l_dir 15 8 in
      let eff_oe  = b_dir &: (~:b_od |: ~:b_val) in
      let eff_out = b_val &: ~:b_od &: eff_oe in
      l_uo, eff_out, eff_oe)
  in

  let uo_lanes     = reduce ~f:( |: ) (List.map lane_outputs ~f:(fun (x, _, _) -> x)) in
  let uio_out_comb = reduce ~f:( |: ) (List.map lane_outputs ~f:(fun (_, x, _) -> x)) in
  let uio_oe_comb  = reduce ~f:( |: ) (List.map lane_outputs ~f:(fun (_, _, x) -> x)) in

  let uo_comb =
    select uo_lanes 7 2
    @: (bit uo_lanes 1 |: i.host_irq)
    @: mux2 i.spi_miso_oe i.spi_miso (bit uo_lanes 0)
  in
  
  let uo_out  = reg spec uo_comb in
  let uio_out = reg spec uio_out_comb in
  let uio_oe  = reg spec uio_oe_comb in

{O. 
  pins_in; pins_prev;
  uo_out; uio_out; uio_oe
}