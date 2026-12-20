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

    host_imem_we      : 'a;
    host_imem_re      : 'a;
    host_imem_addr    : 'a [@bits 10];
    host_imem_wr_data : 'a [@bits 32];

    host_tx_we     : 'a;
    host_rx_re     : 'a;
    host_fifo_lane : 'a [@bits 2];
    host_tx_data   : 'a [@bits 16];

    cfg_lane    : 'a [@bits 2];
    cfg_en_we   : 'a;
    cfg_en      : 'a;
    cfg_halt_we : 'a;
    cfg_halt    : 'a;
    cfg_pc_we   : 'a;
    cfg_pc      : 'a [@bits 10];

    host_irq_clr : 'a;
  } [@@deriving hardcaml]
end

module O = struct
  type 'a t = {
    lane_out : 'a list [@length 4] [@bits 16];
    lane_dir : 'a list [@length 4] [@bits 16];

    host_imem_rd_data : 'a [@bits 32];

    host_rx_data : 'a [@bits 16];
    rx_rdy       : 'a [@bits 4];
    tx_rdy       : 'a [@bits 4];

    lane_en   : 'a [@bits 4];
    lane_halt : 'a [@bits 4];
    host_irq  : 'a;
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

let pick_in_src ~src4 ~pins ~osr_data ~tstamp =
  let lo = mux (select src4 1 0) [ pins; zero 16; ones 16; osr_data ] in
  mux2 (bit src4 2) (mux2 (select src4 1 0 ==:. 0) tstamp (zero 16)) lo

type lane_ctrl = {
  is_ex_lane     : Hardcaml.Signal.t;
  pull_skip      : Hardcaml.Signal.t;
  push_skip      : Hardcaml.Signal.t;
  parks          : Hardcaml.Signal.t;
  issue          : Hardcaml.Signal.t;
  issue_run      : Hardcaml.Signal.t;
  commit         : Hardcaml.Signal.t;
  apull          : Hardcaml.Signal.t;
  peer_push_fire : Hardcaml.Signal.t;
}

let create (i : _ I.t) : _ O.t =
  let spec        = Reg_spec.create ~clock:i.clk ~clear:i.rst () in
  let spec_no_rst = Reg_spec.create ~clock:i.clk () in

  let f1_lane_r    = Variable.reg spec ~width:2 in
  let f2_lane_r    = Variable.reg (Reg_spec.override spec ~clear_to:(of_int ~width:2 3)) ~width:2 in
  let id_lane_r    = Variable.reg (Reg_spec.override spec ~clear_to:(of_int ~width:2 2)) ~width:2 in
  let ex_lane_r    = Variable.reg (Reg_spec.override spec ~clear_to:(of_int ~width:2 1)) ~width:2 in
  (* Pre-decoded one-hot EX lane select to avoid high-fanout 2-to-4 decoding in EX. *)
  let ex_lane_oh_r = Variable.reg (Reg_spec.override spec ~clear_to:(of_int ~width:4 2)) ~width:4 in
  let f1_lane      = f1_lane_r.value in
  let id_lane      = id_lane_r.value in
  let ex_lane      = ex_lane_r.value in
  let ex_lane_oh l = bit ex_lane_oh_r.value l in

  let pin_out   = Array.init 4 ~f:(fun _ -> Variable.reg spec ~width:16) in
  let pin_dir   = Array.init 4 ~f:(fun _ -> Variable.reg spec ~width:16) in
  let pincfg0   = Array.init 4 ~f:(fun _ -> Variable.reg spec ~width:16) in
  let pincfg1   = Array.init 4 ~f:(fun _ -> Variable.reg spec ~width:16) in
  let at_parked = Array.init 4 ~f:(fun _ -> Variable.reg spec ~width:1) in
  let at_replay = Array.init 4 ~f:(fun _ -> Variable.reg spec ~width:1) in
  let host_irq  = Variable.reg spec ~width:1 in

  let park_delay   = Array.init 4 ~f:(fun _ -> Variable.reg spec_no_rst ~width:5) in
  let park_sideset = Array.init 4 ~f:(fun _ -> Variable.reg spec_no_rst ~width:3) in
  let park_cnt     = Array.init 4 ~f:(fun _ -> Variable.reg spec_no_rst ~width:5) in
  let park_in_src  = Array.init 4 ~f:(fun _ -> Variable.reg spec_no_rst ~width:4) in
  let park_io_op   = Array.init 4 ~f:(fun _ -> Variable.reg spec_no_rst ~width:2) in
  let park_is_xchg = Array.init 4 ~f:(fun _ -> Variable.reg spec_no_rst ~width:1) in

  let at_ser_pend = Array.init 2 ~f:(fun _ -> Variable.reg spec ~width:1) in
  let at_ser_tx   = Array.init 2 ~f:(fun _ -> Variable.reg spec_no_rst ~width:1) in
  let at_ser_rx   = Array.init 2 ~f:(fun _ -> Variable.reg spec_no_rst ~width:1) in
  let at_ser_cnt  = Array.init 2 ~f:(fun _ -> Variable.reg spec_no_rst ~width:5) in
  let at_ser_op   = Array.init 2 ~f:(fun _ -> Variable.reg spec_no_rst ~width:2) in

  let event_set_en_w   = wire 1 in
  let event_clr_en_w   = wire 1 in
  let event_clr_mask_w = wire 8 in
  let event_idx_w      = wire 3 in
  let event_we_w       = wire 1 in
  let event_data_w     = wire 8 in

  (* === Submodule Instantiation === *)
  let timebase =
    Timebase.Global.create
      { Timebase.Global.I.
        clk          = i.clk;
        rst          = i.rst;
        evt_set      = event_set_en_w;
        evt_clr      = event_clr_en_w;
        evt_clr_mask = event_clr_mask_w;
        evt_idx      = event_idx_w;
        evt_we       = event_we_w;
        evt_din      = event_data_w;
      }
  in

  let ctx_commit_w    = Array.init 4 ~f:(fun _ -> wire 1) in
  let ctx_jmp_w       = wire 1 in
  let ctx_jmp_pc_w    = wire 10 in
  let ctx_call_w      = wire 1 in
  let ctx_call_pc_w   = wire 10 in
  let ctx_ret_w       = wire 1 in
  let ctx_halt_w      = wire 1 in
  let ctx_delay_w     = wire 5 in
  let ctx_loop_we_w   = wire 1 in
  let ctx_loop_len_w  = wire 10 in
  let ctx_loop_cnt_w  = wire 16 in
  let ctx_z_we_w      = wire 1 in
  let ctx_z_in_w      = wire 1 in
  let ctx_c_we_w      = wire 1 in
  let ctx_c_in_w      = wire 1 in
  let ctx_t_we_w      = Array.init 4 ~f:(fun _ -> wire 1) in
  let ctx_t_in_w      = Array.init 4 ~f:(fun _ -> wire 1) in
  let ctx_late_set_w  = Array.init 4 ~f:(fun _ -> wire 1) in

  let tx_push_w      = Array.init 4 ~f:(fun _ -> wire 1) in
  let tx_push_data_w = Array.init 4 ~f:(fun _ -> wire 16) in
  let tx_pop_w       = Array.init 4 ~f:(fun _ -> wire 1) in
  let rx_push_w      = Array.init 4 ~f:(fun _ -> wire 1) in
  let rx_push_data_w = Array.init 4 ~f:(fun _ -> wire 16) in
  let rx_pop_w       = Array.init 4 ~f:(fun _ -> wire 1) in

  let osr_msb_first_w = Array.init 4 ~f:(fun _ -> wire 1) in
  let isr_msb_first_w = Array.init 4 ~f:(fun _ -> wire 1) in
  let osr_load_w       = Array.init 4 ~f:(fun _ -> wire 1) in
  let osr_apull_w      = Array.init 4 ~f:(fun _ -> wire 1) in
  let osr_shift_w      = Array.init 4 ~f:(fun _ -> wire 1) in
  let osr_load_data_w = Array.init 4 ~f:(fun _ -> wire 16) in
  let isr_load_w      = Array.init 4 ~f:(fun _ -> wire 1) in
  let isr_clear_w     = Array.init 4 ~f:(fun _ -> wire 1) in
  let isr_shift_w     = Array.init 4 ~f:(fun _ -> wire 1) in
  let isr_load_data_w = Array.init 4 ~f:(fun _ -> wire 16) in
  let isr_in_data_w   = Array.init 4 ~f:(fun _ -> wire 16) in
  let osr_cnt_w       = Array.init 4 ~f:(fun _ -> wire 5) in
  let isr_cnt_w       = Array.init 4 ~f:(fun _ -> wire 5) in

  let tport_arm_w         = Array.init 4 ~f:(fun _ -> wire 1) in
  let tport_blocking_w    = wire 1 in
  let tport_dir_w         = wire 1 in
  let tport_mask_w        = wire 16 in
  let tport_val_w         = wire 16 in
  let tport_tcmp_we_w     = Array.init 4 ~f:(fun _ -> wire 1) in
  let tport_tcmp_data_w   = wire 16 in
  let tport_sync_en_w     = Array.init 4 ~f:(fun _ -> wire 1) in
  let tport_sync_offset_w = wire 15 in
  let tport_sync_tcmp_w   = Array.init 4 ~f:(fun _ -> wire 1) in
  let tport_tstamp_we_w   = Array.init 4 ~f:(fun _ -> wire 1) in
  let tport_tper_we_w     = Array.init 4 ~f:(fun _ -> wire 1) in
  let tport_tper_data_w   = wire 16 in

  let wait_active_w    = Array.init 4 ~f:(fun _ -> wire 1) in
  let wait_arm_w       = Array.init 4 ~f:(fun _ -> wire 1) in
  let wait_mode_w      = wire 2 in
  let wait_pol_w       = wire 2 in
  let wait_src_a_w     = wire 4 in
  let wait_src_b_w     = wire 4 in
  let wait_tmo_en_w    = wire 1 in
  let wait_sync_tcmp_w = wire 1 in
  let wait_tmo_we_w    = Array.init 4 ~f:(fun _ -> wire 1) in
  let wait_tmo_din_w   = wire 16 in
  let wait_serdiv_w    = Array.init 4 ~f:(fun _ -> wire 16) in
  let wait_ser_busy_w  = Array.init 4 ~f:(fun _ -> wire 1) in

  let sfr_din_w         = wire 16 in
  let crc_feed_en_w     = Array.init 2 ~f:(fun _ -> wire 1) in
  let crc_feed_data_w   = Array.init 2 ~f:(fun _ -> wire 16) in
  let crc_feed_cnt_w    = Array.init 2 ~f:(fun _ -> wire 5) in
  let crc_crcl_we_w     = Array.init 2 ~f:(fun _ -> wire 1) in
  let crc_crch_we_w     = Array.init 2 ~f:(fun _ -> wire 1) in
  let crc_polyl_we_w    = Array.init 2 ~f:(fun _ -> wire 1) in
  let crc_polyh_we_w    = Array.init 2 ~f:(fun _ -> wire 1) in
  let crc_crcchkl_we_w  = Array.init 2 ~f:(fun _ -> wire 1) in
  let crc_crcchkh_we_w  = Array.init 2 ~f:(fun _ -> wire 1) in
  let crc_rst_en_w      = Array.init 2 ~f:(fun _ -> wire 1) in
  let crc_rst_zero_w    = Array.init 2 ~f:(fun _ -> wire 1) in
  let crc_chk_en_w      = Array.init 2 ~f:(fun _ -> wire 1) in
  let crc_crc32_w       = Array.init 2 ~f:(fun _ -> wire 1) in

  let ser_serdiv_we_w   = Array.init 2 ~f:(fun _ -> wire 1) in
  let ser_sercfg_we_w   = Array.init 2 ~f:(fun _ -> wire 1) in
  let ser_lccfg_we_w    = Array.init 2 ~f:(fun _ -> wire 1) in
  let codec_lut_we_w    = Array.init 2 ~f:(fun _ -> wire 1) in
  let codec_lut_idx_w   = wire 3 in
  let codec_lut_data_w  = wire 8 in
  let ser_start_w       = Array.init 2 ~f:(fun _ -> wire 1) in
  let ser_start_tx_w    = Array.init 2 ~f:(fun _ -> wire 1) in
  let ser_start_rx_w    = Array.init 2 ~f:(fun _ -> wire 1) in
  let ser_start_cnt_w   = Array.init 2 ~f:(fun _ -> wire 5) in
  let ser_start_op_w    = Array.init 2 ~f:(fun _ -> wire 2) in
  let ser_stuff_rst_w   = Array.init 2 ~f:(fun _ -> wire 1) in
  let ser_cdr_rst_w     = Array.init 2 ~f:(fun _ -> wire 1) in
  let ser_osr_bit_w     = Array.init 2 ~f:(fun _ -> wire 1) in

  let lane_blocked l =
    at_parked.(l).value |: wait_active_w.(l) |: at_replay.(l).value
  in

  let ctxs =
    Array.init 4 ~f:(fun l ->
      let is_cfg_lane    = lane_match i.cfg_lane l in
      let is_ex_lane_ctx = ex_lane_oh l in
      Ctx.create
        { Ctx.I.
          clk         = i.clk;
          rst         = i.rst;
          slot_en     = lane_match f1_lane l &: ~:(lane_blocked l);
          commit      = ctx_commit_w.(l);
          cfg_en_we   = i.cfg_en_we &: is_cfg_lane;
          cfg_en      = i.cfg_en;
          cfg_halt_we = i.cfg_halt_we &: is_cfg_lane;
          cfg_halt    = i.cfg_halt;
          cfg_pc_we   = i.cfg_pc_we &: is_cfg_lane;
          cfg_pc      = i.cfg_pc;
          br_en       = ctx_jmp_w;
          br_pc       = ctx_jmp_pc_w;
          call_en     = is_ex_lane_ctx &: ctx_call_w;
          call_pc     = ctx_call_pc_w;
          ret_en      = is_ex_lane_ctx &: ctx_ret_w;
          halt_en     = ctx_halt_w;
          dly_din     = ctx_delay_w;
          loop_we     = is_ex_lane_ctx &: ctx_loop_we_w;
          loop_len    = ctx_loop_len_w;
          loop_cnt    = ctx_loop_cnt_w;
          z_we        = ctx_z_we_w;
          z_in        = ctx_z_in_w;
          c_we        = ctx_c_we_w;
          c_in        = ctx_c_in_w;
          t_we        = ctx_t_we_w.(l);
          t_in        = ctx_t_in_w.(l);
          late_set    = ctx_late_set_w.(l);
        })
  in

  let tx_fifos =
    Array.init 4 ~f:(fun l ->
      Fifo.create ~depth:(if l < 2 then 8 else 4)
        { Fifo.I.
          clk     = i.clk;
          rst     = i.rst;
          push    = tx_push_w.(l);
          wr_data = tx_push_data_w.(l);
          pop     = tx_pop_w.(l);
        })
  in

  let rx_fifos =
    Array.init 4 ~f:(fun l ->
      Fifo.create ~depth:(if l < 2 then 8 else 4)
        { Fifo.I.
          clk     = i.clk;
          rst     = i.rst;
          push    = rx_push_w.(l);
          wr_data = rx_push_data_w.(l);
          pop     = rx_pop_w.(l);
        })
  in

  let shifters =
    Array.init 4 ~f:(fun l ->
      Shift.create
        { Shift.I.
          clk           = i.clk;
          rst           = i.rst;
          osr_msb_first     = osr_msb_first_w.(l);
          isr_msb_first     = isr_msb_first_w.(l);
          osr_load          = osr_load_w.(l);
          osr_shift         = osr_shift_w.(l);
          osr_load_data     = osr_load_data_w.(l);
          osr_autopull      = osr_apull_w.(l);
          osr_autopull_data = tx_fifos.(l).rd_data;
          isr_load          = isr_load_w.(l);
          isr_clear         = isr_clear_w.(l);
          isr_shift         = isr_shift_w.(l);
          isr_load_data     = isr_load_data_w.(l);
          isr_in_data       = isr_in_data_w.(l);
          osr_cnt           = osr_cnt_w.(l);
          isr_cnt           = isr_cnt_w.(l);
        })
  in

  let tports =
    Array.init 4 ~f:(fun l ->
      Timebase.Port.create
        { Timebase.Port.I.
          clk         = i.clk;
          rst         = i.rst;
          time        = timebase.time;
          req         = tport_arm_w.(l);
          req_blk     = tport_blocking_w;
          req_dir     = tport_dir_w;
          req_mask    = tport_mask_w;
          req_val     = tport_val_w;
          tcmp_we     = tport_tcmp_we_w.(l);
          tcmp_din    = tport_tcmp_data_w;
          sync_en     = tport_sync_en_w.(l);
          sync_offset = tport_sync_offset_w;
          sync_tcmp   = tport_sync_tcmp_w.(l);
          tstamp_we   = tport_tstamp_we_w.(l);
          tper_we     = tport_tper_we_w.(l);
          tper_din    = tport_tper_data_w;
        })
  in

  let waits =
    Array.init 4 ~f:(fun l ->
      Wait.create
        { Wait.I.
          clk       = i.clk;
          rst       = i.rst;
          slot_en       = ex_lane_oh l;
          wait_start    = wait_arm_w.(l);
          mode          = wait_mode_w;
          pol           = wait_pol_w;
          src_a         = wait_src_a_w;
          src_b         = wait_src_b_w;
          tmo_en        = wait_tmo_en_w;
          resync_tcmp   = wait_sync_tcmp_w;
          tmo_limit_we  = wait_tmo_we_w.(l);
          tmo_limit_din = wait_tmo_din_w;
          in_base   = select pincfg0.(l).value 7 4;
          serdiv    = wait_serdiv_w.(l);
          pins_in   = i.pins_in;
          pins_prev = i.pins_prev;
          evt       = timebase.evt;
          isr_lo    = select shifters.(l).isr 7 0;
          at_due    = ~:(tports.(l).at_busy) &: tports.(l).at_due;
          ser_busy  = wait_ser_busy_w.(l);
          tx_empty  = tx_fifos.(l).empty;
          rx_full   = rx_fifos.(l).full;
        })
  in

  let crcs =
    Array.init 2 ~f:(fun l ->
      Crc.create
        { Crc.I.
          clk       = i.clk;
          rst       = i.rst;
          feed_en   = crc_feed_en_w.(l);
          feed_data = crc_feed_data_w.(l);
          feed_cnt  = crc_feed_cnt_w.(l);
          crc_lo_we  = crc_crcl_we_w.(l);
          crc_hi_we  = crc_crch_we_w.(l);
          poly_lo_we = crc_polyl_we_w.(l);
          poly_hi_we = crc_polyh_we_w.(l);
          exp_lo_we  = crc_crcchkl_we_w.(l);
          exp_hi_we  = crc_crcchkh_we_w.(l);
          sfr_din    = sfr_din_w;
          rst_en     = crc_rst_en_w.(l);
          rst_zero   = crc_rst_zero_w.(l);
          chk_en     = crc_chk_en_w.(l);
          crc32      = crc_crc32_w.(l);
        })
  in

  let codecs =
    Array.init 2 ~f:(fun l ->
      Line_codec.create
        { Line_codec.I.
          clk           = i.clk;
          rst           = i.rst;
          serdiv_we     = ser_serdiv_we_w.(l);
          sercfg_we     = ser_sercfg_we_w.(l);
          lccfg_we      = ser_lccfg_we_w.(l);
          lut_we        = codec_lut_we_w.(l);
          lut_idx       = codec_lut_idx_w;
          lut_data      = codec_lut_data_w;
          reg_din       = sfr_din_w;
          start         = ser_start_w.(l);
          start_tx      = ser_start_tx_w.(l);
          start_rx      = ser_start_rx_w.(l);
          start_cnt     = ser_start_cnt_w.(l);
          start_op      = ser_start_op_w.(l);
          stuff_rst     = ser_stuff_rst_w.(l);
          cdr_rst       = ser_cdr_rst_w.(l);
          in_base       = select pincfg0.(l).value 7 4;
          pins_in       = i.pins_in;
          pins_prev     = i.pins_prev;
          osr_bit       = ser_osr_bit_w.(l);
          osr_empty     = shifters.(l).osr_empty;
          tx_empty      = tx_fifos.(l).empty;
          isr_will_fill = shifters.(l).isr_next_full;
          rx_full       = rx_fifos.(l).full;
        })
  in

  let lane_ser_busy l =
    if l < 2 then codecs.(l).busy |: at_ser_pend.(l).value else gnd
  in

  Array.iteri (Array.init 4 ~f:Fn.id) ~f:(fun l _ ->
    let link_msb = if l < 2 then codecs.(l).msb_first else gnd in
    wait_active_w.(l)   <== waits.(l).waiting;
    wait_serdiv_w.(l)   <== (if l < 2 then codecs.(l).serdiv else zero 16);
    wait_ser_busy_w.(l) <== lane_ser_busy l;
    osr_msb_first_w.(l) <== link_msb;
    isr_msb_first_w.(l) <== (link_msb |: waits.(l).sync8_shift));

  Array.iteri (Array.init 2 ~f:Fn.id) ~f:(fun l _ ->
    let ser_osr_src = mux2 codecs.(l).tx_auto_pull tx_fifos.(l).rd_data shifters.(l).osr in
    crc_crc32_w.(l)   <== codecs.(l).crc32;
    ser_osr_bit_w.(l) <== mux2 codecs.(l).msb_first (bit ser_osr_src 15) (bit ser_osr_src 0));

  (* === Stage F1/F2: Instruction Fetch === *)
  let host_imem_busy = i.host_imem_we |: i.host_imem_re in
  let f1_ready       = mux f1_lane (List.init 4 ~f:(fun l -> ctxs.(l).rdy)) in
  let f1_blocked     = mux f1_lane (List.init 4 ~f:lane_blocked) in
  let f1_valid       = ~:host_imem_busy &: f1_ready &: ~:f1_blocked in
  let f1_pc          = mux f1_lane (List.init 4 ~f:(fun l -> ctxs.(l).pc)) in

  let imem =
    Sram.create
      { Sram.I.
        clk     = i.clk;
        rst     = i.rst;
        en      = host_imem_busy |: f1_valid;
        wr_en   = i.host_imem_we;
        addr    = mux2 host_imem_busy i.host_imem_addr f1_pc;
        wr_data = i.host_imem_wr_data;
      }
  in

  let f2_valid = Variable.reg spec ~width:1 in
  let id_valid = Variable.reg spec ~width:1 in
  let id_instr = Variable.reg spec_no_rst ~width:32 in

  (* === Stage ID: Decode, Regfile, Jump & SFR Read === *)
  let id_has_link = ~:(bit id_lane 1) in

  let decoder =
    Decode.create
      { Decode.I.
        instr    = id_instr.value;
        has_link = id_has_link;
      }
  in

  let wb_en_w   = wire 1 in
  let wb_addr_w = wire 3 in
  let wb_data_w = wire 16 in

  let regfile =
    Regfile.create
      { Regfile.I.
        clk     = i.clk;
        rst     = i.rst;
        rd_lane = id_lane;
        rs_addr = decoder.rs_idx;
        rt_addr = decoder.rt_idx;
        wr_en   = wb_en_w;
        wr_lane = ex_lane;
        wr_addr = wb_addr_w;
        wr_data = wb_data_w;
      }
  in

  let id_z         = mux id_lane (List.init 4 ~f:(fun l -> ctxs.(l).z)) in
  let id_c         = mux id_lane (List.init 4 ~f:(fun l -> ctxs.(l).c)) in
  let id_t         = mux id_lane (List.init 4 ~f:(fun l -> ctxs.(l).t)) in
  let id_osr_empty = mux id_lane (List.init 4 ~f:(fun l -> shifters.(l).osr_empty)) in
  let id_rx_full   = mux id_lane (List.init 4 ~f:(fun l -> rx_fifos.(l).full)) in
  let id_tx_empty  = mux id_lane (List.init 4 ~f:(fun l -> tx_fifos.(l).empty)) in
  let id_evt_sel   = mux id_lane (List.init 4 ~f:(fun l -> select pincfg1.(l).value 15 13)) in

  let pick_link_1 s0 s1 = id_has_link &: mux2 (bit id_lane 0) s1 s0 in
  let id_ser_busy = mux id_lane (List.init 4 ~f:lane_ser_busy) in
  let id_crc_ok   = pick_link_1 crcs.(0).crc_ok crcs.(1).crc_ok in

  let jump_unit =
    Jump.create
      { Jump.I.
        is_jmp   = decoder.is_jmp;
        cond     = decoder.subop;
        pin_sel  = decoder.pin_sel;
        evt_sel  = id_evt_sel;
        has_link = id_has_link;
        z        = id_z;
        c        = id_c;
        t        = id_t;
        osre     = id_osr_empty;
        rxf      = id_rx_full;
        txe      = id_tx_empty;
        ser_busy = id_ser_busy;
        crc_ok   = id_crc_ok;
        x        = regfile.x_val;
        y        = regfile.y_val;
        pins     = i.pins_in;
        evt      = timebase.evt;
      }
  in

  let sfr_hi = select decoder.sfr_src 4 3 in
  let sfr_lo = select decoder.sfr_src 2 0 in

  let lane_sfr l =
    let lane_status =
      rx_fifos.(l).level
      @: tx_fifos.(l).level
      @: zero 2
      @: (if l < 2 then crcs.(l).crc_ok else gnd)
      @: lane_ser_busy l
      @: ctxs.(l).late
      @: ctxs.(l).t
      @: ctxs.(l).c
      @: ctxs.(l).z
    in
    let grp1 =
      mux sfr_lo
        [ shifters.(l).osr;
          shifters.(l).isr;
          zero 16;
          pin_dir.(l).value;
          zero 16;
          tports.(l).tcmp;
          tports.(l).tstamp;
          waits.(l).tmo_limit;
        ]
    in
    let grp2 =
      if l < 2 then
        mux sfr_lo
          [ tx_fifos.(l).rd_data;
            crcs.(l).crc_lo;
            crcs.(l).crc_hi;
            crcs.(l).poly_lo;
            crcs.(l).poly_hi;
            codecs.(l).serdiv;
            codecs.(l).sercfg;
            codecs.(l).lccfg;
          ]
      else
        mux2 (sfr_lo ==:. 0) tx_fifos.(l).rd_data (zero 16)
    in
    let grp3 =
      mux sfr_lo
        [ lane_status;
          zero 16;
          tports.(l).tper;
          (if l < 2 then crcs.(l).exp_lo else zero 16);
          zero 16;
          pincfg0.(l).value;
          pincfg1.(l).value;
          (if l < 2 then crcs.(l).exp_hi else zero 16);
        ]
    in
    mux2 (bit sfr_hi 1) (mux2 (bit sfr_hi 0) grp3 grp2) grp1
  in

  let id_lane_sfr = mux id_lane (List.init 4 ~f:lane_sfr) in
  let id_sfr =
    mux2 (sfr_hi ==:. 0) regfile.rs_val
      (mux2 (decoder.sfr_src ==:. 10) i.pins_in
        (mux2 (decoder.sfr_src ==:. 12) timebase.time
          (mux2 (decoder.sfr_src ==:. 25) (zero 8 @: timebase.evt)
            (mux2 (decoder.sfr_src ==:. 28) (zero 14 @: id_lane) id_lane_sfr))))
  in

  let ex_valid       = Variable.reg spec ~width:1 in
  let ex_delay       = Variable.reg spec_no_rst ~width:5 in
  let ex_sideset     = Variable.reg spec_no_rst ~width:3 in
  let ex_subop       = Variable.reg spec_no_rst ~width:4 in
  let ex_rd_idx      = Variable.reg spec_no_rst ~width:3 in
  let ex_sfr_dst     = Variable.reg spec_no_rst ~width:5 in
  let ex_sfr_src     = Variable.reg spec_no_rst ~width:5 in
  let ex_mov_op      = Variable.reg spec_no_rst ~width:2 in
  let ex_bit_fn      = Variable.reg spec_no_rst ~width:2 in
  let ex_bit_idx     = Variable.reg spec_no_rst ~width:4 in
  let ex_imm         = Variable.reg spec_no_rst ~width:16 in
  let ex_sys_arg     = Variable.reg spec_no_rst ~width:15 in
  let ex_use_imm     = Variable.reg spec_no_rst ~width:1 in
  let ex_timed       = Variable.reg spec_no_rst ~width:1 in
  let ex_ser         = Variable.reg spec_no_rst ~width:1 in
  let ex_cnt         = Variable.reg spec_no_rst ~width:5 in
  let ex_cnt_raw_lsb = Variable.reg spec_no_rst ~width:1 in
  let ex_out_dst     = Variable.reg spec_no_rst ~width:4 in
  let ex_in_src      = Variable.reg spec_no_rst ~width:4 in
  let ex_io_op       = Variable.reg spec_no_rst ~width:2 in
  let ex_set_dir     = Variable.reg spec_no_rst ~width:1 in
  let ex_set_hi      = Variable.reg spec_no_rst ~width:1 in
  let ex_fifo_block  = Variable.reg spec_no_rst ~width:1 in
  let ex_fifo_cond   = Variable.reg spec_no_rst ~width:1 in
  let ex_push_other  = Variable.reg spec_no_rst ~width:1 in
  let ex_push_dst    = Variable.reg spec_no_rst ~width:2 in
  let ex_wait_mode   = Variable.reg spec_no_rst ~width:2 in
  let ex_wait_pol    = Variable.reg spec_no_rst ~width:2 in
  let ex_wait_src    = Variable.reg spec_no_rst ~width:4 in
  let ex_wait_src_b  = Variable.reg spec_no_rst ~width:4 in
  let ex_wait_tmo_en = Variable.reg spec_no_rst ~width:1 in
  let ex_wait_sync   = Variable.reg spec_no_rst ~width:1 in
  let ex_loop_use_x  = Variable.reg spec_no_rst ~width:1 in
  let ex_loop_cnt    = Variable.reg spec_no_rst ~width:5 in
  let ex_loop_len    = Variable.reg spec_no_rst ~width:5 in

  let ex_is_sys  = Variable.reg spec_no_rst ~width:1 in
  let ex_is_jmp  = Variable.reg spec_no_rst ~width:1 in
  let ex_is_call = Variable.reg spec_no_rst ~width:1 in
  let ex_is_ret  = Variable.reg spec_no_rst ~width:1 in
  let ex_is_wait = Variable.reg spec_no_rst ~width:1 in
  let ex_is_out  = Variable.reg spec_no_rst ~width:1 in
  let ex_is_in   = Variable.reg spec_no_rst ~width:1 in
  let ex_is_set  = Variable.reg spec_no_rst ~width:1 in
  let ex_is_mov  = Variable.reg spec_no_rst ~width:1 in
  let ex_is_push = Variable.reg spec_no_rst ~width:1 in
  let ex_is_pull = Variable.reg spec_no_rst ~width:1 in
  let ex_is_ldi  = Variable.reg spec_no_rst ~width:1 in
  let ex_is_alu  = Variable.reg spec_no_rst ~width:1 in
  let ex_is_bit  = Variable.reg spec_no_rst ~width:1 in
  let ex_is_link = Variable.reg spec_no_rst ~width:1 in
  let ex_is_xchg = Variable.reg spec_no_rst ~width:1 in
  let ex_is_loop = Variable.reg spec_no_rst ~width:1 in

  let ex_rs       = Variable.reg spec_no_rst ~width:16 in
  let ex_rt       = Variable.reg spec_no_rst ~width:16 in
  let ex_x        = Variable.reg spec_no_rst ~width:16 in
  let ex_y        = Variable.reg spec_no_rst ~width:16 in
  let ex_sfr      = Variable.reg spec_no_rst ~width:16 in
  let ex_jmp_taken = Variable.reg spec_no_rst ~width:1 in
  let ex_decr_x   = Variable.reg spec_no_rst ~width:1 in
  let ex_decr_y   = Variable.reg spec_no_rst ~width:1 in

  (* === Stage EX: ALU, Pin Formatting & Per-Lane Control === *)
  let ex_imm8      = select ex_imm.value 7 0 in
  let ex_target    = select ex_imm.value 9 0 in
  let ex_c         = mux ex_lane (List.init 4 ~f:(fun l -> ctxs.(l).c)) in
  let ex_tstamp    = mux ex_lane (List.init 4 ~f:(fun l -> tports.(l).tstamp)) in
  let ex_pincfg0   = mux ex_lane (List.init 4 ~f:(fun l -> pincfg0.(l).value)) in
  let ex_pincfg1   = mux ex_lane (List.init 4 ~f:(fun l -> select pincfg1.(l).value 10 0)) in
  let ex_at_replay = mux ex_lane (List.init 4 ~f:(fun l -> at_replay.(l).value)) in

  let alu =
    Alu.create
      { Alu.I.
        fn  = ex_subop.value;
        a   = ex_rs.value;
        b   = mux2 ex_use_imm.value (zero 8 @: ex_imm8) ex_rt.value;
        cin = ex_c;
      }
  in

  let bit_mask = log_shift sll (one 16) ex_bit_idx.value in
  let bit_result =
    mux ex_bit_fn.value
      [ ex_rs.value |: bit_mask;
        ex_rs.value &: ~:bit_mask;
        ex_rs.value ^: bit_mask;
        ex_rs.value;
      ]
  in
  let bit_zero = (ex_rs.value &: bit_mask) ==:. 0 in

  let mov_result =
    mux ex_mov_op.value
      [ ex_sfr.value;
        ~:(ex_sfr.value);
        reverse ex_sfr.value;
        select ex_sfr.value 7 0 @: select ex_sfr.value 15 8;
      ]
  in

  let ex_is_halt      = ex_is_sys.value &: (ex_subop.value ==:. 1) in
  let ex_is_irq       = ex_is_sys.value &: (ex_subop.value ==:. 2) in
  let ex_is_signal    = ex_is_sys.value &: (ex_subop.value ==:. 3) in
  let ex_is_event_clr = ex_is_sys.value &: (ex_subop.value ==:. 4) in
  let ex_is_sync      = ex_is_sys.value &: (ex_subop.value ==:. 7) in

  let ex_out_pins = ex_is_out.value &: ~:(ex_ser.value) &: (ex_out_dst.value ==:. 0) in
  let ex_out_dir  = ex_is_out.value &: ~:(ex_ser.value) &: (ex_out_dst.value ==:. 1) in
  let ex_out_pc   = ex_is_out.value &: ~:(ex_ser.value) &: (ex_out_dst.value ==:. 2) in
  let ex_out_isr  = ex_is_out.value &: ~:(ex_ser.value) &: (ex_out_dst.value ==:. 4) in

  let ex_autopull       = ex_is_out.value &: (ex_io_op.value ==:. 1) in
  let ex_autopush       = ex_is_in.value  &: (ex_io_op.value ==:. 1) in
  let ex_is_ser_op      = ex_ser.value &: (ex_is_out.value |: ex_is_in.value |: ex_is_xchg.value) in
  let ex_is_timed_op    = ex_timed.value &: (ex_is_set.value |: ex_is_out.value |: ex_is_in.value |: ex_is_xchg.value) in
  let ex_timed_blocking = ~:(ex_ser.value) &: (ex_is_in.value |: ex_is_xchg.value) in

  let peer_tx_full       = mux ex_push_dst.value (List.init 4 ~f:(fun k -> tx_fifos.(k).full)) in
  let peer_host_conflict = i.host_tx_we &: (i.host_fifo_lane ==: ex_push_dst.value) in
  let peer_blocked       = peer_tx_full |: peer_host_conflict in

  (* Per-lane EX control computed locally from each lane's own status flags
     and gated by the registered one-hot ex_lane_oh, avoiding a global
     4:1-mux -> stall/commit -> 1:4-broadcast round-trip across the die. *)
  let lane_ctrl =
    Array.init 4 ~f:(fun l ->
      let is_ex_lane = ex_lane_oh l in
      let osr_empty  = shifters.(l).osr_empty in
      let isr_full   = shifters.(l).isr_full in
      let tx_empty   = tx_fifos.(l).empty in
      let rx_full    = rx_fifos.(l).full in
      let at_busy    = tports.(l).at_busy in
      let at_due     = tports.(l).at_due in
      let at_rpl     = at_replay.(l).value in
      let ser_busy   = lane_ser_busy l in
      let wait_park  = waits.(l).enter_wait in
      let pull_skip  = ex_fifo_cond.value &: ~:osr_empty in
      let push_skip  = ex_fifo_cond.value &: ~:isr_full in
      let push_target_full = mux2 ex_push_other.value peer_blocked rx_full in
      let fifo_stall =
        (ex_is_pull.value &: ~:pull_skip &: ex_fifo_block.value &: tx_empty)
        |: (ex_is_push.value &: ~:push_skip &: ex_fifo_block.value &: push_target_full)
        |: (ex_autopull &: osr_empty &: tx_empty)
        |: (ex_autopush &: isr_full &: rx_full)
      in
      let stall =
        fifo_stall
        |: (ex_is_ser_op &: ser_busy)
        |: (ex_is_timed_op &: at_busy)
      in
      let parks =
        is_ex_lane &: ex_valid.value &: ~:fifo_stall
        &: ex_is_timed_op &: ex_timed_blocking &: ~:at_busy &: ~:at_due
      in
      let issue     = is_ex_lane &: ex_valid.value &: ~:stall in
      let issue_run = issue &: ~:parks in
      let commit    = (issue &: ~:wait_park &: ~:parks) |: (is_ex_lane &: at_rpl) in
      let peer_push_fire =
        issue &: ex_is_push.value &: ~:push_skip &: ex_push_other.value &: ~:peer_blocked
      in
      let apull     =
        is_ex_lane &: ex_valid.value &: ex_autopull &: osr_empty &: ~:tx_empty
        &: ~:(ex_ser.value &: ser_busy)
        &: ~:(ex_timed.value &: at_busy)
      in
      { is_ex_lane; pull_skip; push_skip; parks; issue; issue_run; commit; apull; peer_push_fire })
  in

  let ex_peer_push = reduce ~f:( |: ) (List.init 4 ~f:(fun l -> lane_ctrl.(l).peer_push_fire)) in
  let ex_isr_src   = mux ex_lane (List.init 4 ~f:(fun l -> shifters.(l).isr)) in

  let ex_issue    = reduce ~f:( |: ) (List.init 4 ~f:(fun l -> lane_ctrl.(l).issue)) in
  let ex_apull_en = reduce ~f:( |: ) (List.init 4 ~f:(fun l -> lane_ctrl.(l).apull)) in
  let ex_osr_reg   = mux ex_lane (List.init 4 ~f:(fun l -> shifters.(l).osr)) in
  let ex_tx_head   = mux ex_lane (List.init 4 ~f:(fun l -> tx_fifos.(l).rd_data)) in
  let ex_osr_src   = mux2 ex_apull_en ex_tx_head ex_osr_reg in
  let ex_msb_first = ~:(bit ex_lane 1) &: mux2 (bit ex_lane 0) codecs.(1).msb_first codecs.(0).msb_first in
  let ex_amt       = select ex_cnt.value 3 0 in
  let ex_s16       = bit ex_cnt.value 4 in
  let ex_inv       = zero 4 -: ex_amt in
  let ex_osr_mask  = concat_lsb (List.init 16 ~f:(fun k -> ex_s16 |: (ex_amt >:. k))) in
  let ex_osr_lsb   = ex_osr_src &: ex_osr_mask in
  let ex_osr_msb   = mux2 ex_s16 ex_osr_src (log_shift srl ex_osr_src ex_inv) in
  let ex_osr_data  = mux2 ex_msb_first ex_osr_msb ex_osr_lsb in

  let out_base  = select ex_pincfg0 3 0 in
  let in_base   = select ex_pincfg0 7 4 in
  let set_base  = select ex_pincfg0 11 8 in
  let side_base = select ex_pincfg0 15 12 in
  let out_cnt   = select ex_pincfg1 3 0 in
  let set_cnt   = select ex_pincfg1 7 4 in
  let side_cnt  = select ex_pincfg1 9 8 in
  let side_opt  = bit ex_pincfg1 10 in

  let out_w5  = mux2 (out_cnt <>:. 0) (gnd @: out_cnt) ex_cnt.value in
  let out_raw = mux2 (ex_is_out.value &: (ex_io_op.value ==:. 2)) ~:ex_osr_data ex_osr_data in

  let io_base = mux2 ex_is_set.value set_base out_base in
  let io_w5   = mux2 ex_is_set.value (gnd @: set_cnt) out_w5 in
  let io_raw  = mux2 ex_is_set.value (zero 8 @: ex_imm8) out_raw in
  let io_mask, io_val = pin_field ~base4:io_base ~w5:io_w5 ~val16:io_raw in

  let set_mask_def = mux2 ex_set_hi.value (of_int ~width:16 0xFF00) (of_int ~width:16 0x00FF) in
  let set_val_def  = mux2 ex_set_hi.value (ex_imm8 @: zero 8) (zero 8 @: ex_imm8) in
  let use_set_def  = ex_is_set.value &: (set_cnt ==:. 0) in
  let ex_pin_drive = ex_is_set.value |: ex_out_pins |: ex_out_dir |: (ex_is_xchg.value &: ~:(ex_ser.value)) in
  let ex_pin_mask  = mux2 ex_pin_drive (mux2 use_set_def set_mask_def io_mask) (zero 16) in
  let ex_pin_val   = mux2 use_set_def set_val_def io_val in
  let ex_pin_dir   = mux2 ex_is_set.value ex_set_dir.value ex_out_dir in

  let eff_sideset = mux ex_lane (List.init 4 ~f:(fun l -> mux2 at_replay.(l).value park_sideset.(l).value ex_sideset.value)) in
  let eff_delay   = mux ex_lane (List.init 4 ~f:(fun l -> mux2 at_replay.(l).value park_delay.(l).value ex_delay.value)) in

  let side_en   = (side_cnt <>:. 0) &: (~:side_opt |: bit eff_sideset 2) in
  let side_w5   = zero 3 @: mux2 (side_opt &: (side_cnt ==:. 3)) (of_int ~width:2 2) side_cnt in
  let side_mask_raw, side_val = pin_field ~base4:side_base ~w5:side_w5 ~val16:(zero 13 @: eff_sideset) in
  let side_mask = mux2 side_en side_mask_raw (zero 16) in

  let ex_in_pins = rot_right16 i.pins_in in_base in
  let ex_in_raw  = pick_in_src ~src4:ex_in_src.value ~pins:ex_in_pins ~osr_data:ex_osr_data ~tstamp:ex_tstamp in
  let ex_in_val  = mux2 (~:(ex_is_xchg.value) &: (ex_io_op.value ==:. 2)) ~:ex_in_raw ex_in_raw in

  let mov_gpr_we  = ex_is_mov.value &: (select ex_sfr_dst.value 4 3 ==:. 0) in
  let bit_gpr_we  = ex_is_bit.value &: (ex_bit_fn.value <>:. 3) in
  let jmp_decr_we = ex_is_jmp.value &: (ex_decr_x.value |: ex_decr_y.value) in
  let ex_crc_chk  = ex_is_link.value &: (ex_subop.value ==:. 4) in
  let ex_crc_res  = mux2 (bit ex_lane 0) crcs.(1).crc_match crcs.(0).crc_match in

  wb_en_w <== (ex_issue &: (ex_is_ldi.value |: (ex_is_alu.value &: alu.we) |: bit_gpr_we |: mov_gpr_we |: jmp_decr_we));
  wb_addr_w <==
    mux2 mov_gpr_we (select ex_sfr_dst.value 2 0)
      (mux2 jmp_decr_we (mux2 ex_decr_x.value (of_int ~width:3 6) (of_int ~width:3 7)) ex_rd_idx.value);
  wb_data_w <==
    mux2 ex_is_ldi.value ex_imm.value
      (mux2 ex_is_alu.value alu.y
        (mux2 bit_gpr_we bit_result
          (mux2 mov_gpr_we mov_result
            ((mux2 ex_decr_x.value ex_x.value ex_y.value) -:. 1))));

  event_set_en_w <== (ex_issue &: ex_is_signal);
  event_clr_en_w <== (ex_issue &: ex_is_event_clr);
  event_clr_mask_w <==
    reduce ~f:( |: )
      (List.init 4 ~f:(fun l ->
         mux2 waits.(l).evt_clr_en (binary_to_onehot waits.(l).evt_clr_idx) (zero 8)));
  event_idx_w  <== select ex_sys_arg.value 2 0;
  event_we_w   <== (ex_issue &: ex_is_mov.value &: (ex_sfr_dst.value ==:. 25));
  event_data_w <== select mov_result 7 0;

  ctx_jmp_w       <== (~:ex_at_replay &: ((ex_is_jmp.value &: ex_jmp_taken.value) |: ex_out_pc));
  ctx_jmp_pc_w    <== mux2 ex_out_pc (select ex_osr_data 9 0) ex_target;
  ctx_call_w      <== (~:ex_at_replay &: ex_is_call.value);
  ctx_call_pc_w   <== ex_target;
  ctx_ret_w       <== (~:ex_at_replay &: ex_is_ret.value);
  ctx_halt_w      <== (~:ex_at_replay &: ex_is_halt);
  ctx_delay_w     <== eff_delay;
  ctx_loop_we_w   <== (~:ex_at_replay &: ex_is_loop.value);
  ctx_loop_len_w  <== zero 5 @: ex_loop_len.value;
  ctx_loop_cnt_w  <== mux2 ex_loop_use_x.value ex_x.value (zero 11 @: ex_loop_cnt.value);
  ctx_z_we_w      <== (~:ex_at_replay &: (ex_is_alu.value |: (ex_is_bit.value &: (ex_bit_fn.value ==:. 3)) |: ex_crc_chk));
  ctx_z_in_w      <== mux2 ex_is_alu.value alu.z (mux2 ex_crc_chk ex_crc_res bit_zero);
  ctx_c_we_w      <== (~:ex_at_replay &: ex_is_alu.value &: ((select ex_subop.value 3 2 ==:. 0) |: (ex_subop.value ==:. 12)));
  ctx_c_in_w      <== alu.cout;

  tport_blocking_w    <== ex_timed_blocking;
  tport_dir_w         <== ex_pin_dir;
  tport_mask_w        <== ex_pin_mask;
  tport_val_w         <== ex_pin_val;
  tport_tcmp_data_w   <== mov_result;
  tport_tper_data_w   <== mov_result;
  tport_sync_offset_w <== ex_sys_arg.value;

  wait_mode_w      <== ex_wait_mode.value;
  wait_pol_w       <== ex_wait_pol.value;
  wait_src_a_w     <== ex_wait_src.value;
  wait_src_b_w     <== ex_wait_src_b.value;
  wait_tmo_en_w    <== ex_wait_tmo_en.value;
  wait_sync_tcmp_w <== ex_wait_sync.value;
  wait_tmo_din_w   <== mov_result;
  sfr_din_w        <== mov_result;

  codec_lut_idx_w  <== select ex_cnt.value 2 0;
  codec_lut_data_w <== ex_imm8;

  Array.iteri (Array.init 4 ~f:Fn.id) ~f:(fun l _ ->
    let lc = lane_ctrl.(l) in
    let is_ex_lane     = lc.is_ex_lane in
    let lane_parks     = lc.parks in
    let lane_issue     = lc.issue in
    let lane_issue_run = lc.issue_run in
    let lane_commit    = lc.commit in
    let apull_fire     = lc.apull in
    let is_host_lane   = lane_match i.host_fifo_lane l in
    let mov_wr addr    = lane_issue &: ex_is_mov.value &: (ex_sfr_dst.value ==:. addr) in
    let mov_rd addr    = lane_issue &: ex_is_mov.value &: (ex_sfr_src.value ==:. addr) in

    let pull_fire      = lane_issue &: ex_is_pull.value &: ~:(lc.pull_skip) in
    let own_push_fire  = lane_issue &: ex_is_push.value &: ~:(lc.push_skip) &: ~:(ex_push_other.value) &: ~:(rx_fifos.(l).full) in
    let peer_push_fire = lc.peer_push_fire in
    let apush_norm     = lane_issue_run &: ~:(ex_ser.value) &: ex_autopush &: shifters.(l).isr_next_full in
    let apush_wake     = tports.(l).at_wake &: ~:(park_is_xchg.(l).value) &: (park_io_op.(l).value ==:. 1) &: shifters.(l).isr_next_full in
    let apush_fire     = (apush_norm |: apush_wake) &: ~:(rx_fifos.(l).full) in

    let wake = tports.(l).at_wake in
    let replay_in_base = select pincfg0.(l).value 7 4 in
    let replay_pins = rot_right16 i.pins_in replay_in_base in
    let replay_raw  = pick_in_src ~src4:park_in_src.(l).value ~pins:replay_pins ~osr_data:shifters.(l).osr ~tstamp:tports.(l).tstamp in
    let replay_val  = mux2 (~:(park_is_xchg.(l).value) &: (park_io_op.(l).value ==:. 2)) ~:replay_raw replay_raw in

    let ser_tx_pull   = if l < 2 then codecs.(l).tx_pull   else gnd in
    let ser_osr_shift = if l < 2 then codecs.(l).osr_shift else gnd in
    let ser_isr_shift = if l < 2 then codecs.(l).isr_shift else gnd in
    let ser_isr_bit   = if l < 2 then codecs.(l).isr_bit   else gnd in
    let ser_rx_push   = if l < 2 then codecs.(l).rx_push   else gnd in
    let ser_isr_next =
      if l < 2 then
        mux2 codecs.(l).msb_first
          (select shifters.(l).isr 14 0 @: ser_isr_bit)
          (ser_isr_bit @: select shifters.(l).isr 15 1)
      else zero 16
    in
    let crc_osr_shift = if l < 2 then is_ex_lane &: ex_valid.value &: ex_is_link.value &: (ex_subop.value ==:. 2) else gnd in

    let bit_isr_shift  = ser_isr_shift |: waits.(l).sync8_shift in
    let bit_isr_data   = zero 15 @: mux2 waits.(l).sync8_shift waits.(l).sync8_bit ser_isr_bit in
    let wake_osr_shift = wake &: (park_is_xchg.(l).value |: (park_in_src.(l).value ==:. 3)) in

    ctx_commit_w.(l)   <== lane_commit;
    ctx_t_we_w.(l)     <== waits.(l).tmo_flag_we;
    ctx_t_in_w.(l)     <== waits.(l).tmo_flag_val;
    ctx_late_set_w.(l) <== (tports.(l).at_fire &: tports.(l).at_late);

    let host_to_tx = i.host_tx_we &: is_host_lane in
    let peer_to_tx = ex_peer_push &: (ex_push_dst.value ==:. l) in
    tx_push_w.(l)      <== (host_to_tx |: peer_to_tx);
    tx_push_data_w.(l) <== mux2 host_to_tx i.host_tx_data ex_isr_src;
    tx_pop_w.(l)       <== (pull_fire |: apull_fire |: ser_tx_pull |: mov_rd 16);
    rx_push_w.(l)      <== (own_push_fire |: apush_fire |: ser_rx_push |: mov_wr 16);
    rx_push_data_w.(l) <==
      mux2 (mov_wr 16) mov_result
        (mux2 ser_rx_push ser_isr_next
          (mux2 apush_fire shifters.(l).isr_next shifters.(l).isr));
    rx_pop_w.(l)       <== (i.host_rx_re &: is_host_lane);

    osr_apull_w.(l)     <== (apull_fire |: ser_tx_pull);
    osr_load_w.(l)      <== (pull_fire |: mov_wr 8);
    osr_load_data_w.(l) <== mux2 (mov_wr 8) mov_result (mux2 (tx_fifos.(l).empty &: pull_fire) ex_x.value tx_fifos.(l).rd_data);
    osr_shift_w.(l)     <== ((lane_issue_run &: ~:(ex_ser.value) &: ((ex_is_out.value &: ~:ex_out_pc) |: ex_is_xchg.value |: (ex_is_in.value &: (ex_in_src.value ==:. 3)))) |: crc_osr_shift |: ser_osr_shift |: wake_osr_shift);

    isr_clear_w.(l)     <== (own_push_fire |: peer_push_fire |: apush_fire |: ser_rx_push);
    isr_load_w.(l)      <== mov_wr 9;
    isr_load_data_w.(l) <== mov_result;
    isr_shift_w.(l)     <== ((lane_issue_run &: ~:(ex_ser.value) &: (ex_is_in.value |: ex_is_xchg.value)) |: (lane_issue &: ex_out_isr) |: wake |: bit_isr_shift);
    isr_in_data_w.(l)   <== mux2 bit_isr_shift bit_isr_data (mux2 wake replay_val (mux2 (lane_issue &: ex_out_isr) ex_osr_data ex_in_val));
    osr_cnt_w.(l)       <== mux2 ser_osr_shift (of_int ~width:5 1) (mux2 wake_osr_shift park_cnt.(l).value ex_cnt.value);
    isr_cnt_w.(l)       <== mux2 bit_isr_shift (of_int ~width:5 1) (mux2 wake park_cnt.(l).value ex_cnt.value);

    tport_arm_w.(l)       <== ((lane_issue |: lane_parks) &: ex_is_timed_op);
    tport_tcmp_we_w.(l)   <== mov_wr 13;
    tport_tper_we_w.(l)   <== mov_wr 26;
    tport_sync_en_w.(l)   <== (lane_issue &: ex_is_sync);
    tport_sync_tcmp_w.(l) <== waits.(l).resync_tcmp_en;
    tport_tstamp_we_w.(l) <== waits.(l).timestamp_we;

    wait_arm_w.(l)    <== (is_ex_lane &: ex_valid.value &: ex_is_wait.value &: ~:(at_replay.(l).value));
    wait_tmo_we_w.(l) <== mov_wr 15;

    if l < 2 then begin
      let is_crc_op fn = is_ex_lane &: ex_valid.value &: ex_is_link.value &: (ex_subop.value ==:. fn) in
      let ser_imm_start = lane_issue &: ex_is_ser_op &: (~:(ex_timed.value) |: tports.(l).at_due) in
      let ser_at_fire   = tports.(l).at_fire &: at_ser_pend.(l).value in
      let ser_op_eff    = mux2 ex_is_xchg.value (zero 2) ex_io_op.value in

      let ser_crc_tx = codecs.(l).crc_auto &: (ser_tx_pull |: (apull_fire &: ex_ser.value)) in
      let ser_crc_rx = codecs.(l).crc_auto &: ser_rx_push in
      let ser_crc_en = ser_crc_tx |: ser_crc_rx in

      crc_rst_en_w.(l)    <== is_crc_op 0;
      crc_rst_zero_w.(l)  <== ex_cnt_raw_lsb.value;
      crc_feed_en_w.(l)   <== ((is_crc_op 1 |: is_crc_op 2 |: is_crc_op 3) |: ser_crc_en);
      crc_feed_data_w.(l) <==
        mux2 ser_crc_tx tx_fifos.(l).rd_data
          (mux2 ser_crc_rx ser_isr_next
            (mux2 (ex_subop.value ==:. 1) ex_rs.value
              (mux2 (ex_subop.value ==:. 2) ex_osr_data shifters.(l).isr)));
      crc_feed_cnt_w.(l)  <==
        mux2 ser_crc_en
          (mux2 (apull_fire &: ex_ser.value) ex_cnt.value codecs.(l).cfg_cnt)
          ex_cnt.value;
      crc_crcl_we_w.(l)   <== mov_wr 17;
      crc_crch_we_w.(l)   <== mov_wr 18;
      crc_polyl_we_w.(l)  <== mov_wr 19;
      crc_polyh_we_w.(l)  <== mov_wr 20;
      crc_crcchkl_we_w.(l) <== mov_wr 27;
      crc_crcchkh_we_w.(l) <== mov_wr 31;
      crc_chk_en_w.(l)     <== is_crc_op 4;

      ser_serdiv_we_w.(l) <== mov_wr 21;
      ser_sercfg_we_w.(l) <== mov_wr 22;
      ser_lccfg_we_w.(l)  <== mov_wr 23;
      codec_lut_we_w.(l)  <== is_crc_op 7;
      ser_start_w.(l)     <== (ser_imm_start |: ser_at_fire);
      ser_start_tx_w.(l)  <== mux2 ser_at_fire at_ser_tx.(l).value (ex_is_out.value |: ex_is_xchg.value);
      ser_start_rx_w.(l)  <== mux2 ser_at_fire at_ser_rx.(l).value (ex_is_in.value  |: ex_is_xchg.value);
      ser_start_cnt_w.(l) <== mux2 ser_at_fire at_ser_cnt.(l).value ex_cnt.value;
      ser_start_op_w.(l)  <== mux2 ser_at_fire at_ser_op.(l).value ser_op_eff;
      ser_stuff_rst_w.(l) <== is_crc_op 5;
      ser_cdr_rst_w.(l)   <== is_crc_op 6;
    end);

  (* === Pipeline & Per-Lane State Update === *)
  compile [
    f1_lane_r    <-- f1_lane_r.value +:. 1;
    f2_lane_r    <-- f1_lane_r.value;
    id_lane_r    <-- f2_lane_r.value;
    ex_lane_r    <-- id_lane_r.value;
    ex_lane_oh_r <-- binary_to_onehot id_lane_r.value;
    f2_valid  <-- f1_valid;
    id_valid  <-- f2_valid.value;
    id_instr  <-- imem.rd_data;
    ex_valid  <-- id_valid.value;

    ex_delay       <-- decoder.delay;
    ex_sideset     <-- decoder.sideset;
    ex_subop       <-- decoder.subop;
    ex_rd_idx      <-- decoder.rd_idx;
    ex_sfr_dst     <-- decoder.sfr_dst;
    ex_sfr_src     <-- decoder.sfr_src;
    ex_mov_op      <-- decoder.mov_op;
    ex_bit_fn      <-- decoder.bit_fn;
    ex_bit_idx     <-- decoder.bit_idx;
    ex_imm         <-- decoder.imm;
    ex_sys_arg     <-- decoder.sys_arg;
    ex_use_imm     <-- decoder.use_imm;
    ex_timed       <-- decoder.timed;
    ex_ser         <-- decoder.ser;
    ex_cnt         <-- decoder.cnt;
    ex_cnt_raw_lsb <-- decoder.cnt_raw_lsb;
    ex_out_dst     <-- decoder.out_dst;
    ex_in_src      <-- decoder.in_src;
    ex_io_op       <-- decoder.io_op;
    ex_set_dir     <-- decoder.set_dir;
    ex_set_hi      <-- decoder.set_hi;
    ex_fifo_block  <-- decoder.fifo_block;
    ex_fifo_cond   <-- decoder.fifo_cond;
    ex_push_other  <-- decoder.push_other;
    ex_push_dst    <-- decoder.push_dst;
    ex_wait_mode   <-- decoder.wait_mode;
    ex_wait_pol    <-- decoder.wait_pol;
    ex_wait_src    <-- decoder.wait_src;
    ex_wait_src_b  <-- decoder.wait_src_b;
    ex_wait_tmo_en <-- decoder.wait_tmo_en;
    ex_wait_sync   <-- decoder.wait_sync;
    ex_loop_use_x  <-- decoder.loop_use_x;
    ex_loop_cnt    <-- decoder.loop_cnt;
    ex_loop_len    <-- decoder.loop_len;

    ex_is_sys  <-- decoder.is_sys;
    ex_is_jmp  <-- decoder.is_jmp;
    ex_is_call <-- decoder.is_call;
    ex_is_ret  <-- decoder.is_ret;
    ex_is_wait <-- decoder.is_wait;
    ex_is_out  <-- decoder.is_out;
    ex_is_in   <-- decoder.is_in;
    ex_is_set  <-- decoder.is_set;
    ex_is_mov  <-- decoder.is_mov;
    ex_is_push <-- decoder.is_push;
    ex_is_pull <-- decoder.is_pull;
    ex_is_ldi  <-- decoder.is_ldi;
    ex_is_alu  <-- decoder.is_alu;
    ex_is_bit  <-- decoder.is_bit;
    ex_is_link <-- decoder.is_link;
    ex_is_xchg <-- decoder.is_xchg;
    ex_is_loop <-- decoder.is_loop;

    ex_rs       <-- regfile.rs_val;
    ex_rt       <-- regfile.rt_val;
    ex_x        <-- regfile.x_val;
    ex_y        <-- regfile.y_val;
    ex_sfr       <-- id_sfr;
    ex_jmp_taken <-- jump_unit.taken;
    ex_decr_x    <-- jump_unit.decr_x;
    ex_decr_y    <-- jump_unit.decr_y;

    if_ (ex_issue &: ex_is_irq) [
      host_irq <-- vdd;
    ] @@ elif i.host_irq_clr [
      host_irq <-- gnd;
    ] [];

    proc (List.init 4 ~f:(fun l ->
      let lc = lane_ctrl.(l) in
      let is_ex_lane  = lc.is_ex_lane in
      let lane_parks  = lc.parks in
      let lane_issue  = lc.issue in
      let lane_commit = lc.commit in
      let mov_wr addr = lane_issue &: ex_is_mov.value &: (ex_sfr_dst.value ==:. addr) in
      let imm_pin     = lane_issue &: ~:(ex_timed.value) &: ~:(ex_ser.value) &: (ex_is_set.value |: ex_out_pins |: ex_out_dir |: ex_is_xchg.value) in
      let at_fire     = tports.(l).at_fire in

      let out_next =
        let p0 = pin_out.(l).value in
        let p1 = mux2 lane_commit ((p0 &: ~:side_mask) |: (side_val &: side_mask)) p0 in
        let p2 = mux2 (mov_wr 10) mov_result (mux2 (imm_pin &: ~:ex_pin_dir) ((p1 &: ~:ex_pin_mask) |: (ex_pin_val &: ex_pin_mask)) p1) in
        let p3 = mux2 (at_fire &: ~:(tports.(l).at_dir)) ((p2 &: ~:(tports.(l).at_mask)) |: (tports.(l).at_val &: tports.(l).at_mask)) p2 in
        if l < 2 then
          let ser_out_base = select pincfg0.(l).value 3 0 in
          let p0_oh        = binary_to_onehot ser_out_base in
          let p1_oh        = select p0_oh 14 0 @: msb p0_oh in
          let ser_mask     = mux2 codecs.(l).diff_en (p0_oh |: p1_oh) p0_oh in
          let ser_val      = mux2 codecs.(l).tx_line_bit p0_oh (mux2 codecs.(l).diff_en p1_oh (zero 16)) in
          mux2 codecs.(l).tx_pin_we ((p3 &: ~:ser_mask) |: (ser_val &: ser_mask)) p3
        else
          p3
      in
      let dir_next =
        let d0 = pin_dir.(l).value in
        let d1 = mux2 (mov_wr 11) mov_result (mux2 (imm_pin &: ex_pin_dir) ((d0 &: ~:ex_pin_mask) |: (ex_pin_val &: ex_pin_mask)) d0) in
        mux2 (at_fire &: tports.(l).at_dir) ((d1 &: ~:(tports.(l).at_mask)) |: (tports.(l).at_val &: tports.(l).at_mask)) d1
      in

      proc [
        pin_out.(l) <-- out_next;
        pin_dir.(l) <-- dir_next;
        when_ (mov_wr 29) [ pincfg0.(l) <-- mov_result ];
        when_ (mov_wr 30) [ pincfg1.(l) <-- mov_result ];

        when_ (lane_parks |: (is_ex_lane &: waits.(l).enter_wait)) [
          park_delay.(l)   <-- ex_delay.value;
          park_sideset.(l) <-- ex_sideset.value;
        ];

        when_ lane_parks [
          at_parked.(l)    <-- vdd;
          park_cnt.(l)     <-- ex_cnt.value;
          park_in_src.(l)  <-- ex_in_src.value;
          park_io_op.(l)   <-- ex_io_op.value;
          park_is_xchg.(l) <-- ex_is_xchg.value;
        ];

        if_ tports.(l).at_wake [
          at_parked.(l) <-- gnd;
          at_replay.(l) <-- vdd;
        ] @@ elif waits.(l).wait_done [
          at_replay.(l) <-- vdd;
        ] @@ elif lane_commit [
          at_replay.(l) <-- gnd;
        ] [];

        (if l < 2 then
           let ser_defer = lane_issue &: ex_is_ser_op &: ex_timed.value &: ~:(tports.(l).at_due) in
           if_ (tports.(l).at_fire &: at_ser_pend.(l).value) [
             at_ser_pend.(l) <-- gnd;
           ] @@ elif ser_defer [
             at_ser_pend.(l) <-- vdd;
             at_ser_tx.(l)   <-- (ex_is_out.value |: ex_is_xchg.value);
             at_ser_rx.(l)   <-- (ex_is_in.value  |: ex_is_xchg.value);
             at_ser_cnt.(l)  <-- ex_cnt.value;
             at_ser_op.(l)   <-- mux2 ex_is_xchg.value (zero 2) ex_io_op.value;
           ] []
         else
           proc []);
      ]));
  ];

  { O.
    lane_out          = List.init 4 ~f:(fun l -> pin_out.(l).value);
    lane_dir          = List.init 4 ~f:(fun l -> pin_dir.(l).value);
    host_imem_rd_data = imem.rd_data;
    host_rx_data      = mux i.host_fifo_lane (List.init 4 ~f:(fun l -> rx_fifos.(l).rd_data));
    rx_rdy            = concat_lsb (List.init 4 ~f:(fun l -> ~:(rx_fifos.(l).empty)));
    tx_rdy            = concat_lsb (List.init 4 ~f:(fun l -> ~:(tx_fifos.(l).full)));
    lane_en           = concat_lsb (List.init 4 ~f:(fun l -> ctxs.(l).en));
    lane_halt         = concat_lsb (List.init 4 ~f:(fun l -> ctxs.(l).halt));
    host_irq          = host_irq.value;
  }
