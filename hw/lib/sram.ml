open Base
open Hardcaml
open Signal

module I = struct
  type 'a t = {
    clk     : 'a;
    rst     : 'a;
    en      : 'a;
    wr_en   : 'a;
    addr    : 'a [@bits 10];
    wr_data : 'a [@bits 32];
  } [@@deriving hardcaml]
end

module O = struct
  type 'a t = {
    rd_data : 'a [@bits 32];
  }[@@deriving hardcaml]
end

let create (i : _ I.t) : _ O.t =

  let men = i.en &: ~:(i.rst) in
  let inst =
    Instantiation.create
      ~name:"RM_IHPSG13_1P_1024x32_c2_bm_bist"
      ~instance:"sram"
      ~inputs:
        [ "A_CLK",       i.clk;
          "A_MEN",       men;
          "A_WEN",       i.wr_en;
          "A_REN",       ~:(i.wr_en);
          "A_ADDR",      i.addr;
          "A_DIN",       i.wr_data;
          "A_DLY",       vdd;
          "A_BM",        ones 32;
          "A_BIST_CLK",  gnd;
          "A_BIST_EN",   gnd;
          "A_BIST_MEN",  gnd;
          "A_BIST_WEN",  gnd;
          "A_BIST_REN",  gnd;
          "A_BIST_ADDR", zero 10;
          "A_BIST_DIN",  zero 32;
          "A_BIST_BM",   zero 32;
        ]
      ~outputs:[ "A_DOUT", 32 ]
      ()
  in

{O.rd_data = Map.find_exn inst "A_DOUT"}
