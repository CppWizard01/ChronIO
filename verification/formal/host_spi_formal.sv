`default_nettype none

module host_spi_formal (
    input wire        clk,
    input wire        rst,
    input wire        sck,
    input wire        cs_n,
    input wire        mosi,
    input wire [31:0] imem_dout,
    input wire [15:0] rx_dout,
    input wire [3:0]  rx_rdy,
    input wire [3:0]  tx_rdy,
    input wire [3:0]  lane_en,
    input wire [3:0]  lane_halt
);
    wire        miso;
    wire        miso_oe;
    wire        imem_we;
    wire        imem_re;
    wire [9:0]  imem_addr;
    wire [31:0] imem_din;
    wire        tx_we;
    wire        rx_re;
    wire [1:0]  fifo_lane;
    wire [15:0] tx_din;
    wire [1:0]  cfg_lane;
    wire        cfg_en_we;
    wire        cfg_en;
    wire        cfg_halt_we;
    wire        cfg_halt;
    wire        cfg_pc_we;
    wire [9:0]  cfg_pc;
    wire        irq_clr;

    chronio_host_spi dut (
        .clk         (clk),
        .rst         (rst),
        .sck         (sck),
        .cs_n        (cs_n),
        .mosi        (mosi),
        .imem_dout   (imem_dout),
        .rx_dout     (rx_dout),
        .rx_rdy      (rx_rdy),
        .tx_rdy      (tx_rdy),
        .lane_en     (lane_en),
        .lane_halt   (lane_halt),
        .miso        (miso),
        .miso_oe     (miso_oe),
        .imem_we     (imem_we),
        .imem_re     (imem_re),
        .imem_addr   (imem_addr),
        .imem_din    (imem_din),
        .tx_we       (tx_we),
        .rx_re       (rx_re),
        .fifo_lane   (fifo_lane),
        .tx_din      (tx_din),
        .cfg_lane    (cfg_lane),
        .cfg_en_we   (cfg_en_we),
        .cfg_en      (cfg_en),
        .cfg_halt_we (cfg_halt_we),
        .cfg_halt    (cfg_halt),
        .cfg_pc_we   (cfg_pc_we),
        .cfg_pc      (cfg_pc),
        .irq_clr     (irq_clr)
    );

    reg f_past_valid = 1'b0;
    always @(posedge clk) f_past_valid <= 1'b1;
    always @* if (!f_past_valid) assume(rst);

    // Mirror 2-FF CS_n synchronizer
    reg [1:0] ref_cs_sr = 2'b11;
    always @(posedge clk) begin
        if (rst)
            ref_cs_sr <= 2'b11;
        else
            ref_cs_sr <= {ref_cs_sr[0], cs_n};
    end

    wire any_strobe = imem_we | imem_re | tx_we | rx_re |
                      cfg_en_we | cfg_halt_we | cfg_pc_we | irq_clr;

    always @* begin
        if (f_past_valid) begin
            assert(miso_oe == ~ref_cs_sr[1]);
            assert(!(imem_we && imem_re));
            assert(!(tx_we && rx_re));
        end
    end

`ifdef FAST_COVER
    // Toggle sck cleanly every cycle so 7-byte imem_we reaches cover quickly
    always @(posedge clk) begin
        if (f_past_valid && !rst)
            assume(sck == !$past(sck));
    end
`endif

    always @(posedge clk) begin
        if (f_past_valid && $past(rst)) begin
            assert(miso_oe    == 1'b0);
            assert(any_strobe == 1'b0);
        end

        if (f_past_valid && !$past(rst)) begin
            // No strobe can fire after an inactive CS_n cycle
            if (!$past(miso_oe))
                assert(any_strobe == 1'b0);

            // irq_clr is strictly a 1-cycle pulse
            if ($past(irq_clr))
                assert(!irq_clr);
        end

        cover(!rst && imem_we);
        cover(!rst && imem_re);
        cover(!rst && tx_we);
        cover(!rst && rx_re);
        cover(!rst && cfg_pc_we);
        cover(!rst && irq_clr);
    end
endmodule
