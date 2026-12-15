open Base
open Hardcaml
open Signal
open Always

module I = struct
  type 'a t = {
    clk       : 'a;
    rst       : 'a;
    slot_en   : 'a;
    commit    : 'a;

    cfg_en_we   : 'a;
    cfg_en      : 'a;
    cfg_halt_we : 'a;
    cfg_halt    : 'a;
    cfg_pc_we   : 'a;
    cfg_pc      : 'a [@bits 10];

    br_en   : 'a;
    br_pc   : 'a [@bits 10];

    call_en : 'a;
    call_pc : 'a [@bits 10];

    ret_en  : 'a;
    halt_en : 'a;

    dly_we  : 'a;
    dly_din : 'a [@bits 5];

    loop_we  : 'a;
    loop_len : 'a [@bits 10];
    loop_cnt : 'a [@bits 16];

    z_we     : 'a;
    z_in     : 'a;
    c_we     : 'a;
    c_in     : 'a;
    t_we     : 'a;
    t_in     : 'a;
    late_set : 'a;
    late_clr : 'a;
  } [@@deriving hardcaml]
end

module O = struct
  type 'a t = {
    pc      : 'a [@bits 10];
    rdy     : 'a;
    en      : 'a;
    halt    : 'a;
    dly_cnt : 'a [@bits 5];
    z       : 'a;
    c       : 'a;
    t       : 'a;
    late    : 'a;
  } [@@deriving hardcaml]
end

let create (i : _ I.t) : _ O.t =
  let spec        = Reg_spec.create ~clock:i.clk ~clear:i.rst () in
  let spec_no_rst = Reg_spec.create ~clock:i.clk () in

  let en          = Variable.reg spec ~width:1 in
  let halt        = Variable.reg spec ~width:1 in
  let dly_cnt     = Variable.reg spec ~width:5 in
  let pc          = Variable.reg spec ~width:10 in
  let stack       = Array.init 4 ~f:(fun _ -> Variable.reg spec ~width:10) in

  let loop_active = Variable.reg spec ~width:1 in
  let loop_start  = Variable.reg spec_no_rst ~width:10 in
  let loop_end    = Variable.reg spec_no_rst ~width:10 in
  let loop_rem    = Variable.reg spec_no_rst ~width:16 in

  let z    = Variable.reg spec ~width:1 in
  let c    = Variable.reg spec ~width:1 in
  let t    = Variable.reg spec ~width:1 in
  let late = Variable.reg spec ~width:1 in

  let rdy          = en.value &: ~:(halt.value) &: (dly_cnt.value ==:. 0) in
  let pc_p1        = pc.value +:. 1 in
  let loop_end_hit = loop_active.value &: (pc.value ==: loop_end.value) in
  let loop_wrap =
    loop_end_hit &: ~:(i.call_en |: i.ret_en |: i.br_en |: i.loop_we)
  in
  let loop_dec = (mux2 i.loop_we i.loop_cnt loop_rem.value) -:. 1 in

  compile [
    when_ i.cfg_en_we [ en <-- i.cfg_en ];

    if_ i.cfg_halt_we [
      halt <-- i.cfg_halt;
    ] @@ elif (i.commit &: i.halt_en) [
      halt <-- vdd;
    ] [];

    if_ (i.commit &: i.dly_we) [
      dly_cnt <-- i.dly_din;
    ] @@ elif (i.slot_en &: en.value &: ~:(halt.value) &: (dly_cnt.value <>:. 0)) [
      dly_cnt <-- dly_cnt.value -:. 1;
    ] [];

    if_ i.cfg_pc_we [
      pc <-- i.cfg_pc;
    ] @@ elif i.commit [
      if_ i.call_en [
        pc <-- i.call_pc;
      ] @@ elif i.ret_en [
        pc <-- stack.(0).value;
      ] @@ elif i.br_en [
        pc <-- i.br_pc;
      ] @@ elif loop_wrap [
        pc <-- loop_start.value;
      ] [
        pc <-- pc_p1;
      ];
    ] [];

    when_ i.commit [
      if_ i.call_en [
        stack.(0) <-- pc_p1;
        stack.(1) <-- stack.(0).value;
        stack.(2) <-- stack.(1).value;
        stack.(3) <-- stack.(2).value;
      ] @@ elif i.ret_en [
        stack.(0) <-- stack.(1).value;
        stack.(1) <-- stack.(2).value;
        stack.(2) <-- stack.(3).value;
        stack.(3) <-- zero 10;
      ] [];

      if_ i.loop_we [
        loop_active <-- (i.loop_cnt >:. 1);
        loop_start  <-- pc_p1;
        loop_end    <-- pc.value +: i.loop_len;
        loop_rem    <-- loop_dec;
      ] @@ elif loop_wrap [
        loop_rem <-- loop_dec;
        when_ (loop_rem.value ==:. 1) [
          loop_active <-- gnd;
        ];
      ] [];
    ];

    when_ (i.commit &: i.z_we) [ z <-- i.z_in ];
    when_ (i.commit &: i.c_we) [ c <-- i.c_in ];
    when_ i.t_we               [ t <-- i.t_in ];

    if_ i.late_set [
      late <-- vdd;
    ] @@ elif i.late_clr [
      late <-- gnd;
    ] [];
  ];

  { O.
    pc      = pc.value;
    rdy;
    en      = en.value;
    halt    = halt.value;
    dly_cnt = dly_cnt.value;
    z       = z.value;
    c       = c.value;
    t       = t.value;
    late    = late.value;
  }
