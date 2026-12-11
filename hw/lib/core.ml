open Base
open Hardcaml.Signal
open Hardcaml.Always
module Reg_spec = Hardcaml.Reg_spec

module I = struct
  type 'a t = {
    clk : 'a;
    rst : 'a;

    pins_in   : 'a [@bits 16];
    pins_prev : 'a [@bits 16];

    h_imem_we   : 'a;
    h_imem_re   : 'a;
    h_imem_addr : 'a [@bits 10];
    h_imem_din  : 'a [@bits 32];

    h_tx_we     : 'a;
    h_rx_re     : 'a;
    h_fifo_lane : 'a [@bits 2];
    h_tx_din    : 'a [@bits 16];

    cfg_lane    : 'a [@bits 2];
    cfg_en_we   : 'a;
    cfg_en      : 'a;
    cfg_halt_we : 'a;
    cfg_halt    : 'a;
    cfg_pc_we   : 'a;
    cfg_pc      : 'a [@bits 10];
  } [@@deriving hardcaml]
end

module O = struct
  type 'a t = {
    lane_out : 'a list [@length 4] [@bits 16];
    lane_dir : 'a list [@length 4] [@bits 16];

    h_imem_dout : 'a [@bits 32];

    h_rx_dout : 'a [@bits 16];
    rx_rdy    : 'a [@bits 4];
    tx_rdy    : 'a [@bits 4];

    lane_en  : 'a [@bits 4];
    lane_hlt : 'a [@bits 4];
  } [@@deriving hardcaml]
end

let rot_left16 x amt4 =
  select (log_shift sll (x @: x) amt4) 31 16

let rot_right16 x amt4 =
  select (log_shift srl (x @: x) amt4) 15 0

let mask16_of_w5 w5 =
  concat_lsb (List.init 16 ~f:(fun k -> w5 >:. k))

let pin_field ~base4 ~w5 ~val16 =
  let raw_mask = mask16_of_w5 w5 in
  rot_left16 raw_mask base4, rot_left16 (val16 &: raw_mask) base4

let lane_match lane_sig l = lane_sig ==:. l

let create (i : _ I.t) : _ O.t =
  let spec        = Reg_spec.create ~clock:i.clk ~clear:i.rst () in
  let spec_no_rst = Reg_spec.create ~clock:i.clk () in

  (* 4-stage barrel slot counter *)
  let slot = Variable.reg spec ~width:2 in
  let s0_lane = slot.value in
  let s2_lane = slot.value -:. 2 in
  let s3_lane = slot.value -:. 3 in

  (* Per-lane pin/config & blocking-.AT state *)
  let pin_out = Array.init 4 ~f:(fun _ -> Variable.reg spec ~width:16) in
  let pin_dir = Array.init 4 ~f:(fun _ -> Variable.reg spec ~width:16) in
  let pincfg0 = Array.init 4 ~f:(fun _ -> Variable.reg spec ~width:16) in
  let pincfg1 = Array.init 4 ~f:(fun _ -> Variable.reg spec ~width:16) in
  let at_wait = Array.init 4 ~f:(fun _ -> Variable.reg spec ~width:1) in
  let at_rdy  = Array.init 4 ~f:(fun _ -> Variable.reg spec ~width:1) in

  (* Saved context for blocking IN.AT / XCHG.AT while parked *)
  let at_delay   = Array.init 4 ~f:(fun _ -> Variable.reg spec_no_rst ~width:5) in
  let at_sideset = Array.init 4 ~f:(fun _ -> Variable.reg spec_no_rst ~width:3) in
  let at_cnt5    = Array.init 4 ~f:(fun _ -> Variable.reg spec_no_rst ~width:5) in
  let at_in_src  = Array.init 4 ~f:(fun _ -> Variable.reg spec_no_rst ~width:4) in
  let at_io_op   = Array.init 4 ~f:(fun _ -> Variable.reg spec_no_rst ~width:2) in
  let at_is_xchg = Array.init 4 ~f:(fun _ -> Variable.reg spec_no_rst ~width:1) in

  (* Forward-declared feedback wires resolved in S2/S3 *)
  let evt_set_en_w   = wire 1 in
  let evt_clr_en_w   = wire 1 in
  let evt_idx_w      = wire 3 in
  let evt_mov_we_w   = wire 1 in
  let evt_mov_data_w = wire 8 in

  let tbase =
    Timebase.Global.create
      { Timebase.Global.I.
        clk     = i.clk;
        rst     = i.rst;
        evt_set = evt_set_en_w;
        evt_clr = evt_clr_en_w;
        evt_idx = evt_idx_w;
        evt_we  = evt_mov_we_w;
        evt_din = evt_mov_data_w;
      }
  in

  (* Shared S3->per-lane feedback wires *)
  let ctx_exec_en_w     = Array.init 4 ~f:(fun _ -> wire 1) in
  let ctx_is_branch_w   = wire 1 in
  let ctx_branch_tgt_w  = wire 10 in
  let ctx_is_call_w     = wire 1 in
  let ctx_call_tgt_w    = wire 10 in
  let ctx_is_ret_w      = wire 1 in
  let ctx_is_halt_w     = wire 1 in
  let ctx_delay_val_w   = wire 5 in
  let ctx_loop_setup_w  = wire 1 in
  let ctx_loop_len_w    = wire 10 in
  let ctx_loop_cnt_w    = wire 16 in
  let ctx_z_we_w        = wire 1 in
  let ctx_z_in_w        = wire 1 in
  let ctx_c_we_w        = wire 1 in
  let ctx_c_in_w        = wire 1 in
  let ctx_t_we_w        = Array.init 4 ~f:(fun _ -> wire 1) in
  let ctx_t_in_w        = Array.init 4 ~f:(fun _ -> wire 1) in
  let ctx_late_set_w    = Array.init 4 ~f:(fun _ -> wire 1) in

  let tx_push_w     = Array.init 4 ~f:(fun _ -> wire 1) in
  let tx_pop_w      = Array.init 4 ~f:(fun _ -> wire 1) in
  let rx_push_w     = Array.init 4 ~f:(fun _ -> wire 1) in
  let rx_push_dat_w = Array.init 4 ~f:(fun _ -> wire 16) in
  let rx_pop_w      = Array.init 4 ~f:(fun _ -> wire 1) in

  let sh_osr_load_w   = Array.init 4 ~f:(fun _ -> wire 1) in
  let sh_osr_shift_w  = Array.init 4 ~f:(fun _ -> wire 1) in
  let sh_osr_din_w    = Array.init 4 ~f:(fun _ -> wire 16) in
  let sh_isr_load_w   = Array.init 4 ~f:(fun _ -> wire 1) in
  let sh_isr_clr_w    = Array.init 4 ~f:(fun _ -> wire 1) in
  let sh_isr_shift_w  = Array.init 4 ~f:(fun _ -> wire 1) in
  let sh_isr_ldat_w   = Array.init 4 ~f:(fun _ -> wire 16) in
  let sh_isr_idat_w   = Array.init 4 ~f:(fun _ -> wire 16) in
  let sh_cnt5_w       = Array.init 4 ~f:(fun _ -> wire 5) in

  let tb_arm_w        = Array.init 4 ~f:(fun _ -> wire 1) in
  let tb_arm_blk_w    = wire 1 in
  let tb_arm_dir_w    = wire 1 in
  let tb_arm_mask_w   = wire 16 in
  let tb_arm_val_w    = wire 16 in
  let tb_tcmp_we_w    = Array.init 4 ~f:(fun _ -> wire 1) in
  let tb_tcmp_din_w   = wire 16 in
  let tb_sync_en_w    = Array.init 4 ~f:(fun _ -> wire 1) in
  let tb_sync_off_w   = wire 15 in
  let tb_wsync_w      = Array.init 4 ~f:(fun _ -> wire 1) in
  let tb_tstamp_we_w  = Array.init 4 ~f:(fun _ -> wire 1) in
  let tb_tper_we_w    = Array.init 4 ~f:(fun _ -> wire 1) in
  let tb_tper_din_w   = wire 16 in

  (* Instantiate 4 per-lane contexts, FIFOs, shifters, and timed ports *)
  let ctxs =
    Array.init 4 ~f:(fun l ->
      let is_hl = lane_match i.cfg_lane l in
      Ctx.create
        { Ctx.I.
          clk         = i.clk;
          rst         = i.rst;
          slot_en     = lane_match s0_lane l &: ~:(at_wait.(l).value |: at_rdy.(l).value);
          commit      = ctx_exec_en_w.(l);
          cfg_en_we   = i.cfg_en_we &: is_hl;
          cfg_en      = i.cfg_en;
          cfg_halt_we = i.cfg_halt_we &: is_hl;
          cfg_halt    = i.cfg_halt;
          cfg_pc_we   = i.cfg_pc_we &: is_hl;
          cfg_pc      = i.cfg_pc;
          br_en       = ctx_is_branch_w;
          br_pc       = ctx_branch_tgt_w;
          call_en     = ctx_is_call_w;
          call_pc     = ctx_call_tgt_w;
          ret_en      = ctx_is_ret_w;
          halt_en     = ctx_is_halt_w;
          dly_we      = vdd;
          dly_din     = ctx_delay_val_w;
          loop_we     = ctx_loop_setup_w;
          loop_len    = ctx_loop_len_w;
          loop_cnt    = ctx_loop_cnt_w;
          z_we        = ctx_z_we_w;
          z_in        = ctx_z_in_w;
          c_we        = ctx_c_we_w;
          c_in        = ctx_c_in_w;
          t_we        = ctx_t_we_w.(l);
          t_in        = ctx_t_in_w.(l);
          late_set    = ctx_late_set_w.(l);
          late_clr    = gnd;
        })
  in

  let tx_fifos =
    Array.init 4 ~f:(fun l ->
      Fifo.create
        { Fifo.I.
          clk     = i.clk;
          rst     = i.rst;
          push    = tx_push_w.(l);
          wr_data = i.h_tx_din;
          pop     = tx_pop_w.(l);
        })
  in

  let rx_fifos =
    Array.init 4 ~f:(fun l ->
      Fifo.create
        { Fifo.I.
          clk     = i.clk;
          rst     = i.rst;
          push    = rx_push_w.(l);
          wr_data = rx_push_dat_w.(l);
          pop     = rx_pop_w.(l);
        })
  in

  let shifters =
    Array.init 4 ~f:(fun l ->
      Shift.create
        { Shift.I.
          clk           = i.clk;
          rst           = i.rst;
          msb_first     = gnd;  (* Wave 1 default LSB-first; SERCFG[2] wired in Wave 2 *)
          osr_load      = sh_osr_load_w.(l);
          osr_shift     = sh_osr_shift_w.(l);
          osr_load_data = sh_osr_din_w.(l);
          isr_load      = sh_isr_load_w.(l);
          isr_clear     = sh_isr_clr_w.(l);
          isr_shift     = sh_isr_shift_w.(l);
          isr_load_data = sh_isr_ldat_w.(l);
          isr_in_data   = sh_isr_idat_w.(l);
          cnt5          = sh_cnt5_w.(l);
        })
  in

  let tports =
    Array.init 4 ~f:(fun l ->
      Timebase.Port.create
        { Timebase.Port.I.
          clk         = i.clk;
          rst         = i.rst;
          time        = tbase.time;
          req         = tb_arm_w.(l);
          req_blk     = tb_arm_blk_w;
          req_dir     = tb_arm_dir_w;
          req_mask    = tb_arm_mask_w;
          req_val     = tb_arm_val_w;
          tcmp_we     = tb_tcmp_we_w.(l);
          tcmp_din    = tb_tcmp_din_w;
          sync_en     = tb_sync_en_w.(l);
          sync_offset = tb_sync_off_w;
          sync_tcmp   = tb_wsync_w.(l);
          tstamp_we   = tb_tstamp_we_w.(l);
          tstamp_din  = tbase.time;
          tper_we     = tb_tper_we_w.(l);
          tper_din    = tb_tper_din_w;
        })
  in

  (* --- Stage 0: Lane Select & IMEM Fetch --- *)
  let host_imem_busy = i.h_imem_we |: i.h_imem_re in
  let s0_rdy         = mux s0_lane (List.init 4 ~f:(fun l -> ctxs.(l).rdy)) in
  let s0_wait        =
    mux s0_lane (List.init 4 ~f:(fun l -> at_wait.(l).value |: at_rdy.(l).value))
  in
  let s0_vld         = ~:host_imem_busy &: s0_rdy &: ~:s0_wait in
  let s0_pc          = mux s0_lane (List.init 4 ~f:(fun l -> ctxs.(l).pc)) in

  let imem =
    Sram.create
      { Sram.I.
        clk     = i.clk;
        rst     = i.rst;
        en      = host_imem_busy |: s0_vld;
        wr_en   = i.h_imem_we;
        addr    = mux2 host_imem_busy i.h_imem_addr s0_pc;
        wr_data = i.h_imem_din;
      }
  in

  (* --- Stage 1 -> Stage 2 Pipeline Registers --- *)
  let s1_valid = Variable.reg spec ~width:1 in
  let s2_valid = Variable.reg spec ~width:1 in
  let s2_ir    = Variable.reg spec_no_rst ~width:32 in

  (* --- Stage 2: Decode, Regfile Read, Branch Eval & SFR Mux --- *)
  let dec =
    Decode.create
      { Decode.I.
        instr    = s2_ir.value;
        has_link = ~:(bit s2_lane 1);
      }
  in

  let rf_wr_en_w   = wire 1 in
  let rf_wr_addr_w = wire 3 in
  let rf_wr_data_w = wire 16 in

  let rf =
    Regfile.create
      { Regfile.I.
        clk     = i.clk;
        rst     = i.rst;
        rd_lane = s2_lane;
        rs_addr = dec.rs_gpr;
        rt_addr = dec.rt_gpr;
        wr_en   = rf_wr_en_w;
        wr_lane = s3_lane;
        wr_addr = rf_wr_addr_w;
        wr_data = rf_wr_data_w;
      }
  in

  let s2_z        = mux s2_lane (List.init 4 ~f:(fun l -> ctxs.(l).z)) in
  let s2_c        = mux s2_lane (List.init 4 ~f:(fun l -> ctxs.(l).c)) in
  let s2_t        = mux s2_lane (List.init 4 ~f:(fun l -> ctxs.(l).t)) in
  let s2_late     = mux s2_lane (List.init 4 ~f:(fun l -> ctxs.(l).late)) in
  let s2_osr      = mux s2_lane (List.init 4 ~f:(fun l -> shifters.(l).osr)) in
  let s2_isr      = mux s2_lane (List.init 4 ~f:(fun l -> shifters.(l).isr)) in
  let s2_osr_emp  = mux s2_lane (List.init 4 ~f:(fun l -> shifters.(l).osr_empty)) in
  let s2_rx_full  = mux s2_lane (List.init 4 ~f:(fun l -> rx_fifos.(l).full)) in
  let s2_tx_emp   = mux s2_lane (List.init 4 ~f:(fun l -> tx_fifos.(l).empty)) in
  let s2_tx_lvl   = mux s2_lane (List.init 4 ~f:(fun l -> tx_fifos.(l).level)) in
  let s2_rx_lvl   = mux s2_lane (List.init 4 ~f:(fun l -> rx_fifos.(l).level)) in
  let s2_tx_head  = mux s2_lane (List.init 4 ~f:(fun l -> tx_fifos.(l).rd_data)) in
  let s2_pindir   = mux s2_lane (List.init 4 ~f:(fun l -> pin_dir.(l).value)) in
  let s2_tcmp     = mux s2_lane (List.init 4 ~f:(fun l -> tports.(l).tcmp)) in
  let s2_tstamp   = mux s2_lane (List.init 4 ~f:(fun l -> tports.(l).tstamp)) in
  let s2_tper     = mux s2_lane (List.init 4 ~f:(fun l -> tports.(l).tper)) in
  let s2_pincfg0  = mux s2_lane (List.init 4 ~f:(fun l -> pincfg0.(l).value)) in
  let s2_pincfg1  = mux s2_lane (List.init 4 ~f:(fun l -> pincfg1.(l).value)) in

  let br =
    Branch.create
      { Branch.I.
        is_jmp   = dec.is_jmp;
        cond     = dec.sub4;
        pin_sel  = dec.pin_sel;
        evt_sel  = select s2_pincfg1 15 13;
        has_link = ~:(bit s2_lane 1);
        z        = s2_z;
        c        = s2_c;
        t        = s2_t;
        osre     = s2_osr_emp;
        rxf      = s2_rx_full;
        txe      = s2_tx_emp;
        ser_busy = gnd;
        crc_ok   = gnd;
        x        = rf.x_val;
        y        = rf.y_val;
        pins     = i.pins_in;
        evt      = tbase.evt;
      }
  in

  let s2_status =
    gnd @: s2_rx_lvl @: gnd @: s2_tx_lvl @: zero 4 @: s2_late @: s2_t @: s2_c @: s2_z
  in

  let s2_sfr_val =
    let is_gpr = select dec.sfr_src 4 3 ==:. 0 in
    let named_sfr =
      mux dec.sfr_src
        (List.init 32 ~f:(fun idx ->
           match idx with
           | 8  -> s2_osr
           | 9  -> s2_isr
           | 10 -> i.pins_in
           | 11 -> s2_pindir
           | 12 -> tbase.time
           | 13 -> s2_tcmp
           | 14 -> s2_tstamp
           | 16 -> s2_tx_head
           | 24 -> s2_status
           | 25 -> zero 8 @: tbase.evt
           | 26 -> s2_tper
           | 28 -> zero 14 @: s2_lane
           | 29 -> s2_pincfg0
           | 30 -> s2_pincfg1
           | _  -> zero 16))
    in
    mux2 is_gpr rf.rs_val named_sfr
  in

  (* --- Stage 2 -> Stage 3 Pipeline Registers --- *)
  let s3_valid      = Variable.reg spec ~width:1 in
  let s3_delay      = Variable.reg spec_no_rst ~width:5 in
  let s3_sideset    = Variable.reg spec_no_rst ~width:3 in
  let s3_sub4       = Variable.reg spec_no_rst ~width:4 in
  let s3_rd_gpr     = Variable.reg spec_no_rst ~width:3 in
  let s3_sfr_dst    = Variable.reg spec_no_rst ~width:5 in
  let s3_sfr_src    = Variable.reg spec_no_rst ~width:5 in
  let s3_mov_op     = Variable.reg spec_no_rst ~width:2 in
  let s3_bit_fn     = Variable.reg spec_no_rst ~width:2 in
  let s3_bit_idx    = Variable.reg spec_no_rst ~width:4 in
  let s3_imm16      = Variable.reg spec_no_rst ~width:16 in
  let s3_sys_arg    = Variable.reg spec_no_rst ~width:15 in
  let s3_imm_en     = Variable.reg spec_no_rst ~width:1 in
  let s3_at         = Variable.reg spec_no_rst ~width:1 in
  let s3_cnt5       = Variable.reg spec_no_rst ~width:5 in
  let s3_out_dst    = Variable.reg spec_no_rst ~width:4 in
  let s3_in_src     = Variable.reg spec_no_rst ~width:4 in
  let s3_io_op      = Variable.reg spec_no_rst ~width:2 in
  let s3_set_dir    = Variable.reg spec_no_rst ~width:1 in
  let s3_set_hi     = Variable.reg spec_no_rst ~width:1 in
  let s3_fifo_blk   = Variable.reg spec_no_rst ~width:1 in
  let s3_fifo_cond  = Variable.reg spec_no_rst ~width:1 in
  let s3_wait_mode  = Variable.reg spec_no_rst ~width:2 in
  let s3_wait_src_a = Variable.reg spec_no_rst ~width:4 in
  let s3_wait_sync  = Variable.reg spec_no_rst ~width:1 in
  let s3_loop_use_x = Variable.reg spec_no_rst ~width:1 in
  let s3_loop_cnt5  = Variable.reg spec_no_rst ~width:5 in
  let s3_loop_len5  = Variable.reg spec_no_rst ~width:5 in

  let s3_is_sys  = Variable.reg spec_no_rst ~width:1 in
  let s3_is_jmp  = Variable.reg spec_no_rst ~width:1 in
  let s3_is_call = Variable.reg spec_no_rst ~width:1 in
  let s3_is_ret  = Variable.reg spec_no_rst ~width:1 in
  let s3_is_wait = Variable.reg spec_no_rst ~width:1 in
  let s3_is_out  = Variable.reg spec_no_rst ~width:1 in
  let s3_is_in   = Variable.reg spec_no_rst ~width:1 in
  let s3_is_set  = Variable.reg spec_no_rst ~width:1 in
  let s3_is_mov  = Variable.reg spec_no_rst ~width:1 in
  let s3_is_push = Variable.reg spec_no_rst ~width:1 in
  let s3_is_pull = Variable.reg spec_no_rst ~width:1 in
  let s3_is_ldi  = Variable.reg spec_no_rst ~width:1 in
  let s3_is_alu  = Variable.reg spec_no_rst ~width:1 in
  let s3_is_bit  = Variable.reg spec_no_rst ~width:1 in
  let s3_is_xchg = Variable.reg spec_no_rst ~width:1 in
  let s3_is_loop = Variable.reg spec_no_rst ~width:1 in

  let s3_rs       = Variable.reg spec_no_rst ~width:16 in
  let s3_rt       = Variable.reg spec_no_rst ~width:16 in
  let s3_x        = Variable.reg spec_no_rst ~width:16 in
  let s3_y        = Variable.reg spec_no_rst ~width:16 in
  let s3_sfr      = Variable.reg spec_no_rst ~width:16 in
  let s3_br_taken = Variable.reg spec_no_rst ~width:1 in
  let s3_dec_x    = Variable.reg spec_no_rst ~width:1 in
  let s3_dec_y    = Variable.reg spec_no_rst ~width:1 in

  (* --- Stage 3: Execute & Writeback --- *)
  let s3_imm8    = select s3_imm16.value 7 0 in
  let s3_target  = select s3_imm16.value 9 0 in
  let s3_c       = mux s3_lane (List.init 4 ~f:(fun l -> ctxs.(l).c)) in
  let s3_osr_emp = mux s3_lane (List.init 4 ~f:(fun l -> shifters.(l).osr_empty)) in
  let s3_osr_dat = mux s3_lane (List.init 4 ~f:(fun l -> shifters.(l).osr_out_data)) in
  let s3_isr_ful = mux s3_lane (List.init 4 ~f:(fun l -> shifters.(l).isr_full)) in
  let s3_tx_emp  = mux s3_lane (List.init 4 ~f:(fun l -> tx_fifos.(l).empty)) in
  let s3_rx_full = mux s3_lane (List.init 4 ~f:(fun l -> rx_fifos.(l).full)) in
  let s3_at_due  = mux s3_lane (List.init 4 ~f:(fun l -> tports.(l).at_due)) in
  let s3_at_busy = mux s3_lane (List.init 4 ~f:(fun l -> tports.(l).at_busy)) in
  let s3_tstamp  = mux s3_lane (List.init 4 ~f:(fun l -> tports.(l).tstamp)) in
  let s3_pincfg0 = mux s3_lane (List.init 4 ~f:(fun l -> pincfg0.(l).value)) in
  let s3_pincfg1 = mux s3_lane (List.init 4 ~f:(fun l -> pincfg1.(l).value)) in
  let s3_at_rdy  = mux s3_lane (List.init 4 ~f:(fun l -> at_rdy.(l).value)) in

  let alu =
    Alu.create
      { Alu.I.
        fn  = s3_sub4.value;
        a   = s3_rs.value;
        b   = mux2 s3_imm_en.value (zero 8 @: s3_imm8) s3_rt.value;
        cin = s3_c;
      }
  in

  let bit_mask = log_shift sll (one 16) s3_bit_idx.value in
  let bit_res =
    mux s3_bit_fn.value
      [ s3_rs.value |: bit_mask;
        s3_rs.value &: ~:bit_mask;
        s3_rs.value ^: bit_mask;
        s3_rs.value;
      ]
  in
  let bit_z = (s3_rs.value &: bit_mask) ==:. 0 in

  let mov_res =
    mux s3_mov_op.value
      [ s3_sfr.value;
        ~:(s3_sfr.value);
        reverse s3_sfr.value;
        select s3_sfr.value 7 0 @: select s3_sfr.value 15 8;
      ]
  in

  let s3_is_halt = s3_is_sys.value &: (s3_sub4.value ==:. 1) in
  let s3_is_sig  = s3_is_sys.value &: (s3_sub4.value ==:. 3) in
  let s3_is_clr  = s3_is_sys.value &: (s3_sub4.value ==:. 4) in
  let s3_is_sync = s3_is_sys.value &: (s3_sub4.value ==:. 7) in

  let s3_out_pins = s3_is_out.value &: (s3_out_dst.value ==:. 0) in
  let s3_out_dir  = s3_is_out.value &: (s3_out_dst.value ==:. 1) in
  let s3_out_pc   = s3_is_out.value &: (s3_out_dst.value ==:. 2) in
  let s3_out_isr  = s3_is_out.value &: (s3_out_dst.value ==:. 4) in

  let s3_autopull = s3_is_out.value &: (s3_io_op.value ==:. 1) in
  let s3_autopush = s3_is_in.value  &: (s3_io_op.value ==:. 1) in

  let s3_is_at_op       = s3_at.value &: (s3_is_set.value |: s3_is_out.value |: s3_is_in.value |: s3_is_xchg.value) in
  let s3_at_is_block_op = s3_is_in.value |: s3_is_xchg.value in
  let s3_at_defer_block =
    s3_valid.value &: s3_is_at_op &: s3_at_is_block_op &: ~:s3_at_busy &: ~:s3_at_due
  in

  let s3_pull_skip  = s3_fifo_cond.value &: ~:s3_osr_emp in
  let s3_push_skip  = s3_fifo_cond.value &: ~:s3_isr_ful in
  let s3_wait_time  = s3_is_wait.value &: (s3_wait_mode.value ==:. 3) &: (select s3_wait_src_a.value 1 0 ==:. 0) in

  let s3_stall =
    (s3_is_pull.value &: ~:s3_pull_skip &: s3_fifo_blk.value &: s3_tx_emp)
    |: (s3_is_push.value &: ~:s3_push_skip &: s3_fifo_blk.value &: s3_rx_full)
    |: (s3_autopull &: s3_osr_emp &: s3_tx_emp)
    |: (s3_autopush &: s3_isr_ful &: s3_rx_full)
    |: (s3_is_at_op &: s3_at_busy)
    |: s3_at_defer_block
    |: (s3_wait_time &: ~:s3_at_due)
  in

  let s3_issue  = s3_valid.value &: ~:s3_stall in
  let s3_commit = s3_issue |: s3_at_rdy in

  (* Pin field decode for SET, OUT/XCHG, and Sideset in S3 *)
  let out_base = select s3_pincfg0 3 0 in
  let in_base  = select s3_pincfg0 7 4 in
  let set_base = select s3_pincfg0 11 8 in
  let ss_base  = select s3_pincfg0 15 12 in
  let out_cnt  = select s3_pincfg1 3 0 in
  let set_cnt  = select s3_pincfg1 7 4 in
  let ss_cnt   = select s3_pincfg1 9 8 in
  let ss_opt   = bit s3_pincfg1 10 in

  let set_mask_cfg, set_val_cfg =
    pin_field ~base4:set_base ~w5:(gnd @: set_cnt) ~val16:(zero 8 @: s3_imm8)
  in
  let set_mask_def = mux2 s3_set_hi.value (of_int ~width:16 0xFF00) (of_int ~width:16 0x00FF) in
  let set_val_def  = mux2 s3_set_hi.value (s3_imm8 @: zero 8) (zero 8 @: s3_imm8) in
  let set_mask = mux2 (set_cnt <>:. 0) set_mask_cfg set_mask_def in
  let set_val  = mux2 (set_cnt <>:. 0) set_val_cfg set_val_def in

  let out_w5   = mux2 (out_cnt <>:. 0) (gnd @: out_cnt) s3_cnt5.value in
  let out_raw  = mux2 (s3_is_out.value &: (s3_io_op.value ==:. 2)) ~:s3_osr_dat s3_osr_dat in
  let out_mask, out_val = pin_field ~base4:out_base ~w5:out_w5 ~val16:out_raw in

  let s3_pin_mask = mux2 s3_is_set.value set_mask (mux2 (s3_out_pins |: s3_out_dir |: s3_is_xchg.value) out_mask (zero 16)) in
  let s3_pin_val  = mux2 s3_is_set.value set_val out_val in
  let s3_pin_dir  = mux2 s3_is_set.value s3_set_dir.value s3_out_dir in

  let eff_sideset = mux s3_lane (List.init 4 ~f:(fun l -> mux2 at_rdy.(l).value at_sideset.(l).value s3_sideset.value)) in
  let eff_delay   = mux s3_lane (List.init 4 ~f:(fun l -> mux2 at_rdy.(l).value at_delay.(l).value s3_delay.value)) in

  let ss_en    = (ss_cnt <>:. 0) &: (~:ss_opt |: bit eff_sideset 2) in
  let ss_w5    = zero 3 @: mux2 (ss_opt &: (ss_cnt ==:. 3)) (of_int ~width:2 2) ss_cnt in
  let ss_mask_raw, ss_val = pin_field ~base4:ss_base ~w5:ss_w5 ~val16:(zero 13 @: eff_sideset) in
  let ss_mask  = mux2 ss_en ss_mask_raw (zero 16) in

  (* IN data source mux in S3 *)
  let s3_in_pins = rot_right16 i.pins_in in_base in
  let s3_in_raw =
    mux s3_in_src.value
      (List.init 16 ~f:(fun k ->
         match k with
         | 0 -> s3_in_pins
         | 2 -> ones 16
         | 3 -> s3_osr_dat
         | 4 -> s3_tstamp
         | _ -> zero 16))
  in
  let s3_in_val = mux2 (~:(s3_is_xchg.value) &: (s3_io_op.value ==:. 2)) ~:s3_in_raw s3_in_raw in

  (* Regfile writeback *)
  let mov_gpr_we = s3_is_mov.value &: (select s3_sfr_dst.value 4 3 ==:. 0) in
  let bit_gpr_we = s3_is_bit.value &: (s3_bit_fn.value <>:. 3) in
  let jmp_dec_we = s3_is_jmp.value &: (s3_dec_x.value |: s3_dec_y.value) in

  rf_wr_en_w <== (s3_issue &: (s3_is_ldi.value |: (s3_is_alu.value &: alu.we) |: bit_gpr_we |: mov_gpr_we |: jmp_dec_we));
  rf_wr_addr_w <==
    mux2 mov_gpr_we (select s3_sfr_dst.value 2 0)
      (mux2 jmp_dec_we (mux2 s3_dec_x.value (of_int ~width:3 6) (of_int ~width:3 7)) s3_rd_gpr.value);
  rf_wr_data_w <==
    mux2 s3_is_ldi.value s3_imm16.value
      (mux2 s3_is_alu.value alu.y
        (mux2 bit_gpr_we bit_res
          (mux2 mov_gpr_we mov_res
            ((mux2 s3_dec_x.value s3_x.value s3_y.value) -:. 1))));

  (* Global EVT assignments *)
  evt_set_en_w   <== (s3_issue &: s3_is_sig);
  evt_clr_en_w   <== (s3_issue &: s3_is_clr);
  evt_idx_w      <== select s3_sys_arg.value 2 0;
  evt_mov_we_w   <== (s3_issue &: s3_is_mov.value &: (s3_sfr_dst.value ==:. 25));
  evt_mov_data_w <== select mov_res 7 0;

  (* Shared Ctx & Port S3 inputs *)
  ctx_is_branch_w  <== (~:s3_at_rdy &: ((s3_is_jmp.value &: s3_br_taken.value) |: s3_out_pc));
  ctx_branch_tgt_w <== mux2 s3_out_pc (select s3_osr_dat 9 0) s3_target;
  ctx_is_call_w    <== (~:s3_at_rdy &: s3_is_call.value);
  ctx_call_tgt_w   <== s3_target;
  ctx_is_ret_w     <== (~:s3_at_rdy &: s3_is_ret.value);
  ctx_is_halt_w    <== (~:s3_at_rdy &: s3_is_halt);
  ctx_delay_val_w  <== eff_delay;
  ctx_loop_setup_w <== (~:s3_at_rdy &: s3_is_loop.value);
  ctx_loop_len_w   <== zero 5 @: s3_loop_len5.value;
  ctx_loop_cnt_w   <== mux2 s3_loop_use_x.value s3_x.value (zero 11 @: s3_loop_cnt5.value);
  ctx_z_we_w       <== (~:s3_at_rdy &: (s3_is_alu.value |: (s3_is_bit.value &: (s3_bit_fn.value ==:. 3))));
  ctx_z_in_w       <== mux2 s3_is_alu.value alu.z bit_z;
  ctx_c_we_w       <== (~:s3_at_rdy &: s3_is_alu.value &: ((select s3_sub4.value 3 2 ==:. 0) |: (s3_sub4.value ==:. 12)));
  ctx_c_in_w       <== alu.cout;

  tb_arm_blk_w  <== s3_at_is_block_op;
  tb_arm_dir_w  <== s3_pin_dir;
  tb_arm_mask_w <== s3_pin_mask;
  tb_arm_val_w  <== s3_pin_val;
  tb_tcmp_din_w <== mov_res;
  tb_tper_din_w <== mov_res;
  tb_sync_off_w <== s3_sys_arg.value;

  (* Per-lane control signal resolution *)
  Array.iteri (Array.init 4 ~f:Fn.id) ~f:(fun l _ ->
    let is_s3  = lane_match s3_lane l in
    let exec   = is_s3 &: s3_commit in
    let norm   = is_s3 &: s3_issue in
    let is_hf  = lane_match i.h_fifo_lane l in
    let mov_wr addr = norm &: s3_is_mov.value &: (s3_sfr_dst.value ==:. addr) in
    let mov_rd addr = norm &: s3_is_mov.value &: (s3_sfr_src.value ==:. addr) in

    let pull_fire = norm &: s3_is_pull.value &: ~:s3_pull_skip in
    let apull_fire = norm &: s3_autopull &: s3_osr_emp in
    let push_fire = norm &: s3_is_push.value &: ~:s3_push_skip &: ~:(rx_fifos.(l).full) in
    let apush_norm = norm &: s3_autopush &: shifters.(l).isr_next_full in
    let apush_wake = tports.(l).at_wake &: ~:(at_is_xchg.(l).value) &: (at_io_op.(l).value ==:. 1) &: shifters.(l).isr_next_full in
    let apush_fire = apush_norm |: apush_wake in

    let wake = tports.(l).at_wake in
    let wake_in_base = select pincfg0.(l).value 7 4 in
    let wake_pins = rot_right16 i.pins_in wake_in_base in
    let wake_in_raw =
      mux at_in_src.(l).value
        (List.init 16 ~f:(fun k ->
           match k with
           | 0 -> wake_pins
           | 2 -> ones 16
           | 3 -> shifters.(l).osr_out_data
           | 4 -> tports.(l).tstamp
           | _ -> zero 16))
    in
    let wake_in_val = mux2 (~:(at_is_xchg.(l).value) &: (at_io_op.(l).value ==:. 2)) ~:wake_in_raw wake_in_raw in

    ctx_exec_en_w.(l)  <== exec;
    ctx_t_we_w.(l)     <== (norm &: s3_wait_time &: s3_at_due);
    ctx_t_in_w.(l)     <== gnd;
    ctx_late_set_w.(l) <== (tports.(l).at_fire &: tports.(l).at_late);

    tx_push_w.(l)     <== (i.h_tx_we &: is_hf);
    tx_pop_w.(l)      <== (pull_fire |: apull_fire |: mov_rd 16);
    rx_push_w.(l)     <== (push_fire |: apush_fire |: mov_wr 16);
    rx_push_dat_w.(l) <== mux2 (mov_wr 16) mov_res (mux2 apush_fire shifters.(l).isr_next shifters.(l).isr);
    rx_pop_w.(l)      <== (i.h_rx_re &: is_hf);

    sh_osr_load_w.(l)  <== (pull_fire |: apull_fire |: mov_wr 8);
    sh_osr_din_w.(l)   <== mux2 (mov_wr 8) mov_res (mux2 (tx_fifos.(l).empty &: pull_fire) s3_x.value tx_fifos.(l).rd_data);
    sh_osr_shift_w.(l) <== (norm &: ((s3_is_out.value &: ~:s3_out_pc) |: s3_is_xchg.value |: (s3_is_in.value &: (s3_in_src.value ==:. 3))));

    sh_isr_clr_w.(l)   <== (push_fire |: apush_fire);
    sh_isr_load_w.(l)  <== mov_wr 9;
    sh_isr_ldat_w.(l)  <== mov_res;
    sh_isr_shift_w.(l) <== ((norm &: ~:(s3_at.value) &: (s3_is_in.value |: s3_is_xchg.value)) |: (norm &: s3_out_isr) |: wake);
    sh_isr_idat_w.(l)  <== mux2 wake wake_in_val (mux2 (norm &: s3_out_isr) s3_osr_dat s3_in_val);
    sh_cnt5_w.(l)      <== mux2 wake at_cnt5.(l).value s3_cnt5.value;

    tb_arm_w.(l)       <== (is_s3 &: s3_valid.value &: s3_is_at_op &: ~:(tports.(l).at_busy));
    tb_tcmp_we_w.(l)   <== mov_wr 13;
    tb_tper_we_w.(l)   <== mov_wr 26;
    tb_sync_en_w.(l)   <== (norm &: s3_is_sync);
    tb_wsync_w.(l)     <== (norm &: s3_wait_time &: s3_at_due &: s3_wait_sync.value);
    tb_tstamp_we_w.(l) <== (norm &: s3_wait_time &: s3_at_due));

  (* Clocked pipeline & per-lane pin/config updates *)
  compile [
    slot     <-- slot.value +:. 1;
    s1_valid <-- s0_vld;
    s2_valid <-- s1_valid.value;
    s2_ir    <-- imem.rd_data;
    s3_valid <-- s2_valid.value;

    s3_delay      <-- dec.delay;
    s3_sideset    <-- dec.sideset;
    s3_sub4       <-- dec.sub4;
    s3_rd_gpr     <-- dec.rd_gpr;
    s3_sfr_dst    <-- dec.sfr_dst;
    s3_sfr_src    <-- dec.sfr_src;
    s3_mov_op     <-- dec.mov_op;
    s3_bit_fn     <-- dec.bit_fn;
    s3_bit_idx    <-- dec.bit_idx;
    s3_imm16      <-- dec.imm16;
    s3_sys_arg    <-- dec.sys_arg;
    s3_imm_en     <-- dec.imm_en;
    s3_at         <-- dec.at;
    s3_cnt5       <-- dec.cnt5;
    s3_out_dst    <-- dec.out_dst;
    s3_in_src     <-- dec.in_src;
    s3_io_op      <-- dec.io_op;
    s3_set_dir    <-- dec.set_dir;
    s3_set_hi     <-- dec.set_hi;
    s3_fifo_blk   <-- dec.fifo_blk;
    s3_fifo_cond  <-- dec.fifo_cond;
    s3_wait_mode  <-- dec.wait_mode;
    s3_wait_src_a <-- dec.wait_src_a;
    s3_wait_sync  <-- dec.wait_sync_tcmp;
    s3_loop_use_x <-- dec.loop_use_x;
    s3_loop_cnt5  <-- dec.loop_cnt5;
    s3_loop_len5  <-- dec.loop_len5;

    s3_is_sys  <-- dec.is_sys;
    s3_is_jmp  <-- dec.is_jmp;
    s3_is_call <-- dec.is_call;
    s3_is_ret  <-- dec.is_ret;
    s3_is_wait <-- dec.is_wait;
    s3_is_out  <-- dec.is_out;
    s3_is_in   <-- dec.is_in;
    s3_is_set  <-- dec.is_set;
    s3_is_mov  <-- dec.is_mov;
    s3_is_push <-- dec.is_push;
    s3_is_pull <-- dec.is_pull;
    s3_is_ldi  <-- dec.is_ldi;
    s3_is_alu  <-- dec.is_alu;
    s3_is_bit  <-- dec.is_bit;
    s3_is_xchg <-- dec.is_xchg;
    s3_is_loop <-- dec.is_loop;

    s3_rs       <-- rf.rs_val;
    s3_rt       <-- rf.rt_val;
    s3_x        <-- rf.x_val;
    s3_y        <-- rf.y_val;
    s3_sfr      <-- s2_sfr_val;
    s3_br_taken <-- br.taken;
    s3_dec_x    <-- br.dec_x;
    s3_dec_y    <-- br.dec_y;

    proc (List.init 4 ~f:(fun l ->
      let is_s3 = lane_match s3_lane l in
      let norm  = is_s3 &: s3_issue in
      let comm  = is_s3 &: s3_commit in
      let mov_wr addr = norm &: s3_is_mov.value &: (s3_sfr_dst.value ==:. addr) in
      let imm_pin = norm &: ~:(s3_at.value) &: (s3_is_set.value |: s3_out_pins |: s3_out_dir |: s3_is_xchg.value) in
      let fire    = tports.(l).at_fire in

      let out_next =
        let p0 = pin_out.(l).value in
        let p1 = mux2 comm ((p0 &: ~:ss_mask) |: (ss_val &: ss_mask)) p0 in
        let p2 = mux2 (mov_wr 10) mov_res (mux2 (imm_pin &: ~:s3_pin_dir) ((p1 &: ~:s3_pin_mask) |: (s3_pin_val &: s3_pin_mask)) p1) in
        mux2 (fire &: ~:(tports.(l).at_dir)) ((p2 &: ~:(tports.(l).at_mask)) |: (tports.(l).at_val &: tports.(l).at_mask)) p2
      in
      let dir_next =
        let d0 = pin_dir.(l).value in
        let d1 = mux2 (mov_wr 11) mov_res (mux2 (imm_pin &: s3_pin_dir) ((d0 &: ~:s3_pin_mask) |: (s3_pin_val &: s3_pin_mask)) d0) in
        mux2 (fire &: tports.(l).at_dir) ((d1 &: ~:(tports.(l).at_mask)) |: (tports.(l).at_val &: tports.(l).at_mask)) d1
      in

      proc [
        pin_out.(l) <-- out_next;
        pin_dir.(l) <-- dir_next;
        when_ (mov_wr 29) [ pincfg0.(l) <-- mov_res ];
        when_ (mov_wr 30) [ pincfg1.(l) <-- mov_res ];

        when_ (is_s3 &: s3_at_defer_block) [
          at_wait.(l)    <-- vdd;
          at_delay.(l)   <-- s3_delay.value;
          at_sideset.(l) <-- s3_sideset.value;
          at_cnt5.(l)    <-- s3_cnt5.value;
          at_in_src.(l)  <-- s3_in_src.value;
          at_io_op.(l)   <-- s3_io_op.value;
          at_is_xchg.(l) <-- s3_is_xchg.value;
        ];

        if_ tports.(l).at_wake [
          at_wait.(l) <-- gnd;
          at_rdy.(l)  <-- vdd;
        ] @@ elif comm [
          at_rdy.(l)  <-- gnd;
        ] [];
      ]));
  ];

  { O.
    lane_out    = List.init 4 ~f:(fun l -> pin_out.(l).value);
    lane_dir    = List.init 4 ~f:(fun l -> pin_dir.(l).value);
    h_imem_dout = imem.rd_data;
    h_rx_dout   = mux i.h_fifo_lane (List.init 4 ~f:(fun l -> rx_fifos.(l).rd_data));
    rx_rdy      = concat_lsb (List.init 4 ~f:(fun l -> ~:(rx_fifos.(l).empty)));
    tx_rdy      = concat_lsb (List.init 4 ~f:(fun l -> ~:(tx_fifos.(l).full)));
    lane_en     = concat_lsb (List.init 4 ~f:(fun l -> ctxs.(l).en));
    lane_hlt    = concat_lsb (List.init 4 ~f:(fun l -> ctxs.(l).hlt));
  }
