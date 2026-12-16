open Base
open Hardcaml
open Signal

module I = struct
  type 'a t = {
    clk   : 'a;
    rst   : 'a;

    rd_lane : 'a [@bits 2];
    rs_addr : 'a [@bits 3];
    rt_addr : 'a [@bits 3];

    wr_en   : 'a;
    wr_lane : 'a [@bits 2];
    wr_addr : 'a [@bits 3];
    wr_data : 'a [@bits 16];

  } [@@deriving hardcaml]
end

module O = struct
  type 'a t = {
    rs_val : 'a [@bits 16];
    rt_val : 'a [@bits 16];
    x_val  : 'a [@bits 16];
    y_val  : 'a [@bits 16];

  } [@@deriving hardcaml]
end

let create (i : _ I.t) : _ O.t = 

  let spec = Reg_spec.create ~clock:i.clk ~clear:i.rst () in

  let regs = 
    Array.init 4 ~f:(fun lane->
      Array.init 8 ~f:(fun r ->
        let we = (i.wr_en) &: (i.wr_lane ==:. lane) &: (i.wr_addr ==:. r) in
        reg spec ~enable:we i.wr_data))
  in

  let lane_regs =
    Array.init 8 ~f:(fun r ->
      mux i.rd_lane [ regs.(0).(r); regs.(1).(r); regs.(2).(r); regs.(3).(r) ])
  in

  let lane_regs_list = Array.to_list lane_regs in

  let rs_val = mux i.rs_addr lane_regs_list in
  let rt_val = mux i.rt_addr lane_regs_list in
  let x_val  = lane_regs.(6) in
  let y_val  = lane_regs.(7) in
  
{ O. rs_val; rt_val; x_val; y_val }
