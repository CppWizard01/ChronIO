open Hardcaml.Signal
module Reg_spec = Hardcaml.Reg_spec

module I = struct
  type 'a t = {
    ui_in  : 'a [@bits 8];
    uio_in : 'a [@bits 8];
    ena    : 'a;
    clk    : 'a;
    rst_n  : 'a;
  } [@@deriving hardcaml]
end

module O = struct
  type 'a t = {
    uo_out  : 'a [@bits 8];
    uio_out : 'a [@bits 8];
    uio_oe  : 'a [@bits 8];
  } [@@deriving hardcaml]
end

let create (i : _ I.t) : _ O.t =
  let rst_in   = ~:(i.rst_n) |: ~:(i.ena) in
  let rst_spec = Reg_spec.create ~clock:i.clk () in
  let rst      = reg rst_spec (reg rst_spec rst_in) in

  let pins_in_w   = wire 16 in
  let pins_prev_w = wire 16 in
  let imem_dout_w = wire 32 in
  let rx_dout_w   = wire 16 in
  let rx_rdy_w    = wire 4 in
  let tx_rdy_w    = wire 4 in
  let lane_en_w   = wire 4 in
  let lane_halt_w = wire 4 in

  let spi =
    Host_spi.create
      { Host_spi.I.
        clk       = i.clk;
        rst;
        sck       = bit i.ui_in 0;
        cs_n      = bit i.ui_in 1;
        mosi      = bit i.ui_in 2;
        imem_dout = imem_dout_w;
        rx_dout   = rx_dout_w;
        rx_rdy    = rx_rdy_w;
        tx_rdy    = tx_rdy_w;
        lane_en   = lane_en_w;
        lane_halt = lane_halt_w;
      }
  in

  let core =
    Core.create
      { Core.I.
        clk               = i.clk;
        rst;
        pins_in           = pins_in_w;
        pins_prev         = pins_prev_w;
        host_imem_we      = spi.imem_we;
        host_imem_re      = spi.imem_re;
        host_imem_addr    = spi.imem_addr;
        host_imem_wr_data = spi.imem_din;
        host_tx_we        = spi.tx_we;
        host_rx_re        = spi.rx_re;
        host_fifo_lane    = spi.fifo_lane;
        host_tx_data      = spi.tx_din;
        cfg_lane          = spi.cfg_lane;
        cfg_en_we         = spi.cfg_en_we;
        cfg_en            = spi.cfg_en;
        cfg_halt_we       = spi.cfg_halt_we;
        cfg_halt          = spi.cfg_halt;
        cfg_pc_we         = spi.cfg_pc_we;
        cfg_pc            = spi.cfg_pc;
        host_irq_clr      = spi.irq_clr;
      }
  in

  let gpio =
    Gpio_ctrl.create
      { Gpio_ctrl.I.
        clk         = i.clk;
        rst;
        ui_in       = i.ui_in;
        uio_in      = i.uio_in;
        lane_out    = core.lane_out;
        lane_dir    = core.lane_dir;
        spi_miso    = spi.miso;
        spi_miso_oe = spi.miso_oe;
        host_irq    = core.host_irq;
      }
  in

  pins_in_w   <== gpio.pins_in;
  pins_prev_w <== gpio.pins_prev;
  imem_dout_w <== core.host_imem_rd_data;
  rx_dout_w   <== core.host_rx_data;
  rx_rdy_w    <== core.rx_rdy;
  tx_rdy_w    <== core.tx_rdy;
  lane_en_w   <== core.lane_en;
  lane_halt_w <== core.lane_halt;

  { O.
    uo_out  = gpio.uo_out;
    uio_out = gpio.uio_out;
    uio_oe  = gpio.uio_oe;
  }
