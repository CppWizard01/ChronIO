open Hardcaml
open Signal

module I = struct
  type 'a t = {
    instr    : 'a [@bits 32];
    has_link : 'a [@bits 1];
  } [@@deriving hardcaml]
end

module O = struct
  type 'a t = {
    delay : 'a [@bits 5];
    sideset : 'a [@bits 3];

    is_sys  : 'a;
    is_jmp  : 'a;
    is_call : 'a;
    is_ret  : 'a;
    is_wait : 'a;
    is_out  : 'a;
    is_in   : 'a;
    is_set  : 'a;
    is_mov  : 'a;
    is_push : 'a;
    is_pull : 'a;
    is_ldi  : 'a;
    is_alu  : 'a;
    is_bit  : 'a;
    is_link : 'a;
    is_xchg : 'a;
    is_loop : 'a;

    subop   : 'a [@bits 4];
    addr    : 'a [@bits 10];
    imm     : 'a [@bits 16]; 
    imm8    : 'a [@bits 8];
    use_imm : 'a [@bits 1];
    sys_arg : 'a [@bits 15];
    pin_sel : 'a [@bits 4];
    sfr_dst : 'a [@bits 5];
    sfr_src : 'a [@bits 5];
    mov_op  : 'a [@bits 2];
    bit_fn  : 'a [@bits 2];
    bit_idx : 'a [@bits 4];
    rd_idx  : 'a [@bits 3];
    rs_idx  : 'a [@bits 3]; 
    rt_idx  : 'a [@bits 3];

    timed       : 'a [@bits 1];
    ser         : 'a [@bits 1]; 
    cnt         : 'a [@bits 5]; 
    cnt_raw_lsb : 'a [@bits 1]; 
    out_dst     : 'a [@bits 4];
    in_src      : 'a [@bits 4];
    io_op       : 'a [@bits 2];
    set_dir     : 'a [@bits 1];
    set_hi      : 'a [@bits 1];
    fifo_block  : 'a [@bits 1];
    fifo_cond   : 'a [@bits 1];
    push_other  : 'a [@bits 1];
    push_dst    : 'a [@bits 2];
    wait_mode   : 'a [@bits 2];
    wait_pol    : 'a [@bits 2];
    wait_src    : 'a [@bits 4];
    wait_src_b  : 'a [@bits 4];
    wait_tmo_en : 'a [@bits 1];
    wait_sync   : 'a [@bits 1]; 
    loop_use_x  : 'a [@bits 1];
    loop_cnt    : 'a [@bits 5];
    loop_len    : 'a [@bits 5];

  } [@@deriving hardcaml]
end

let create (i : _ I.t) : _ O.t = 
  let open Chronio_isa in
  let open Opcode in
  
  let opcode = Slice.opcode i.instr in
  let is op = (opcode ==: Opcode.to_signal op) in
  let subop = select i.instr 18 15 in

  let is_jmp  = is JMP in
  let is_call = is CALL in
  let is_ret  = is RET in
  let is_out  = is OUT in
  let is_in   = is IN in
  let is_set  = is SET in
  let is_mov  = is MOV in
  let is_push = is PUSH in
  let is_pull = is PULL in
  let is_ldi  = is LDI in
  let is_alu  = is ALU in
  let is_bit  = is BIT in
  let is_xchg = is XCHG in
  let is_loop = is LOOP in
  let is_sys  = (is SYS)  &: ~:(bit i.instr 18) in
  let is_wait = (is WAIT) &: ~:(bit i.instr 18) in
  let is_link = (is LINK) &: ~:(bit i.instr 18) &: (i.has_link) in

  let delay = Slice.delay i.instr in
  let sideset = Slice.sideset i.instr in

  let addr       = select i.instr 9 0 in
  let imm        = select i.instr 15 0 in
  let imm8       = select i.instr 7 0 in
  let use_imm    = bit    i.instr 8 in
  let sys_arg    = select i.instr 14 0 in
  let pin_sel    = select i.instr 13 10 in
  let sfr_dst    = select i.instr 18 14 in
  let sfr_src    = select i.instr 13 9 in
  let mov_op     = select i.instr 8 7 in
  let bit_fn     = select i.instr 18 17 in
  let bit_idx    = select i.instr 3 0 in
  let rt_idx     = select i.instr 2 0 in

  let timed       = Slice.at_bit i.instr in
  let cnt_raw_lsb = bit i.instr 8 in
  let set_dir     = bit i.instr 15 in
  let set_hi      = bit i.instr 14 in
  let fifo_block  = bit i.instr 18 in
  let fifo_cond   = bit i.instr 17 in
  let push_other  = bit i.instr 16 in
  let push_dst    = select i.instr 15 14 in
  let wait_mode   = select i.instr 17 16 in
  let wait_pol    = select i.instr 15 14 in
  let wait_src    = select i.instr 13 10 in
  let wait_src_b  = select i.instr 9 6 in
  let wait_tmo_en = bit i.instr 5 in
  let wait_sync   = bit i.instr 4 in
  let loop_use_x  = bit i.instr 18 in

  let decode_cnt4 x = (x ==:. 0) @: x in

  let cnt      = decode_cnt4 (Slice.cnt4 i.instr) in
  let loop_cnt = decode_cnt4 (select i.instr 17 14) in
  let loop_len = decode_cnt4 (select i.instr 13 10) in

  let ser = (Slice.ser_bit i.instr) &: (i.has_link) in

  let io_sel = select i.instr 15 12 in
  let io_oob = io_sel >:. 4 in
  let out_dst = mux2 io_oob (Chronio_isa.Out_dst.to_signal NULL) io_sel in
  let in_src  = mux2 io_oob (Chronio_isa.In_src.to_signal  NULL) io_sel in

  let o = select i.instr 7 6 in
  let io_op = mux2 (o ==:. 3) (zero 2) (o) in

  let rd_idx =
    mux2 is_ldi (select i.instr 18 16)
      (mux2 is_alu (select i.instr 14 12)
        (select i.instr 16 14)) in

  let rs_idx =
    mux2 (is_alu |: is_mov) (select i.instr 11 9)
      (mux2 is_bit (select i.instr 13 11)
        (select i.instr 14 12)) in

  { O.
    delay; sideset;
    is_sys; is_jmp; is_call; is_ret; is_wait; is_out; is_in; is_set;
    is_mov; is_push; is_pull; is_ldi; is_alu; is_bit; is_link; is_xchg; is_loop;
    subop; addr; imm; imm8; use_imm; sys_arg; pin_sel; sfr_dst; sfr_src;
    mov_op; bit_fn; bit_idx; rd_idx; rs_idx; rt_idx;
    timed; ser; cnt; cnt_raw_lsb; out_dst; in_src; io_op; set_dir; set_hi;
    fifo_block; fifo_cond; push_other; push_dst; wait_mode; wait_pol; wait_src; wait_src_b;
    wait_tmo_en; wait_sync; loop_use_x; loop_cnt; loop_len;
  }
