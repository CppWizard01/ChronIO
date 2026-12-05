open Base
open Stdio
open Hardcaml
open Hardcaml_waveterm
open Chronio_hw

let%expect_test "ChronIO ALU" =
  let module Sim = Cyclesim.With_interface (Alu.I) (Alu.O) in
  let sim = Sim.create Alu.create in
  let waves, sim = Waveform.create sim in
  let i = Cyclesim.inputs sim in
  let o = Cyclesim.outputs sim in

  let step op a b cin =
    i.fn  := Bits.of_int ~width:4 (Chronio_isa.Alu_op.to_int op);
    i.a   := Bits.of_int ~width:16 a;
    i.b   := Bits.of_int ~width:16 b;
    i.cin := Bits.of_int ~width:1 cin;
    Cyclesim.cycle sim;
    printf "%-5s a=%04X b=%04X cin=%d -> y=%04X z=%d cout=%d we=%d\n"
      (Sexp.to_string (Chronio_isa.Alu_op.sexp_of_t op))
      a b cin
      (Bits.to_int !(o.y))
      (Bits.to_int !(o.z))
      (Bits.to_int !(o.cout))
      (Bits.to_int !(o.we))
  in

  (* Add your test calls here! Examples: *)
  step ADD   0xFFFF 0x0001 0;  (* overflow: y=0000, z=1, cout=1, we=1 *)
  step SUB   0x0005 0x0006 0;  (* borrow:   y=FFFF, z=0, cout=1, we=1 *)
  step SBC   0x0005 0x0005 1;  (* borrow:   y=FFFF, z=0, cout=1, we=1 *)
  step CMP   0x0005 0x0005 0;  (* equal:    y=0000, z=1, cout=0, we=0 *)
  step TST   0x00F0 0x000F 1;  (* zero:     y=0000, z=1, cout=1, we=0 *)
  step ASR   0x8000 0x0004 0;  (* sign ext: y=F800, z=0, cout=0, we=1 *)
  step ROL   0x8001 0x0001 0;  (* rotate:   y=0003, z=0, cout=0, we=1 *)
  step PAR   0x0007 0x0000 0;  (* odd 1s:   y=0001, z=0, cout=0, we=1 *)
  step BREV8 0x12B4 0x0000 0;  (* rev low8: y=002D, z=0, cout=0, we=1 *)

  Waveform.print ~display_width:105 waves;
  [%expect {|
    ADD   a=FFFF b=0001 cin=0 -> y=0000 z=1 cout=1 we=1
    SUB   a=0005 b=0006 cin=0 -> y=FFFF z=0 cout=1 we=1
    SBC   a=0005 b=0005 cin=1 -> y=FFFF z=0 cout=1 we=1
    CMP   a=0005 b=0005 cin=0 -> y=0000 z=1 cout=0 we=0
    TST   a=00F0 b=000F cin=1 -> y=0000 z=1 cout=1 we=0
    ASR   a=8000 b=0004 cin=0 -> y=F800 z=0 cout=0 we=1
    ROL   a=8001 b=0001 cin=0 -> y=0003 z=0 cout=0 we=1
    PAR   a=0007 b=0000 cin=0 -> y=0001 z=0 cout=0 we=1
    BREV8 a=12B4 b=0000 cin=0 -> y=002D z=0 cout=0 we=1
    ┌Signals───────────┐┌Waves──────────────────────────────────────────────────────────────────────────────┐
    │                  ││────────┬───────────────────────┬───────┬───────┬───────┬───────┬───────           │
    │a                 ││ FFFF   │0005                   │00F0   │8000   │8001   │0007   │12B4              │
    │                  ││────────┴───────────────────────┴───────┴───────┴───────┴───────┴───────           │
    │                  ││────────┬───────┬───────────────┬───────┬───────┬───────┬───────────────           │
    │b                 ││ 0001   │0006   │0005           │000F   │0004   │0001   │0000                      │
    │                  ││────────┴───────┴───────────────┴───────┴───────┴───────┴───────────────           │
    │cin               ││                ┌───────┐       ┌───────┐                                          │
    │                  ││────────────────┘       └───────┘       └───────────────────────────────           │
    │                  ││────────┬───────┬───────┬───────┬───────┬───────┬───────┬───────┬───────           │
    │fn                ││ 0      │1      │3      │C      │D      │9      │A      │E      │F                 │
    │                  ││────────┴───────┴───────┴───────┴───────┴───────┴───────┴───────┴───────           │
    │cout              ││────────────────────────┐       ┌───────┐                                          │
    │                  ││                        └───────┘       └───────────────────────────────           │
    │we                ││────────────────────────┐               ┌───────────────────────────────           │
    │                  ││                        └───────────────┘                                          │
    │                  ││────────┬───────────────┬───────────────┬───────┬───────┬───────┬───────           │
    │y                 ││ 0000   │FFFF           │0000           │F800   │0003   │0001   │002D              │
    │                  ││────────┴───────────────┴───────────────┴───────┴───────┴───────┴───────           │
    └──────────────────┘└───────────────────────────────────────────────────────────────────────────────────┘
    |}]