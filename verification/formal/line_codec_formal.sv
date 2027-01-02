`default_nettype none

module line_codec_formal (
    input wire        clk,
    input wire        rst,
    input wire        serdiv_we,
    input wire        sercfg_we,
    input wire        lccfg_we,
    input wire        lut_we,
    input wire [2:0]  lut_idx,
    input wire [7:0]  lut_data,
    input wire [15:0] reg_din,
    input wire        start,
    input wire        start_tx,
    input wire        start_rx,
    input wire [4:0]  start_cnt,
    input wire [1:0]  start_op,
    input wire        stuff_rst,
    input wire        cdr_rst,
    input wire [3:0]  in_base,
    input wire [15:0] pins_in,
    input wire [15:0] pins_prev,
    input wire        osr_bit,
    input wire        osr_empty,
    input wire        tx_empty,
    input wire        isr_will_fill,
    input wire        rx_full
);
    wire [15:0] serdiv;
    wire [15:0] sercfg;
    wire [15:0] lccfg;
    wire        msb_first;
    wire        crc32;
    wire        diff_en;
    wire        crc_auto;
    wire [4:0]  cfg_cnt;
    wire        busy;
    wire        tx_pin_we;
    wire        tx_line_bit;
    wire        osr_shift;
    wire        tx_auto_pull;
    wire        tx_pull;
    wire        isr_shift;
    wire        isr_bit;
    wire        rx_push;

    chronio_line_codec dut (
        .clk           (clk),
        .rst           (rst),
        .serdiv_we     (serdiv_we),
        .sercfg_we     (sercfg_we),
        .lccfg_we      (lccfg_we),
        .lut_we        (lut_we),
        .lut_idx       (lut_idx),
        .lut_data      (lut_data),
        .reg_din       (reg_din),
        .start         (start),
        .start_tx      (start_tx),
        .start_rx      (start_rx),
        .start_cnt     (start_cnt),
        .start_op      (start_op),
        .stuff_rst     (stuff_rst),
        .cdr_rst       (cdr_rst),
        .in_base       (in_base),
        .pins_in       (pins_in),
        .pins_prev     (pins_prev),
        .osr_bit       (osr_bit),
        .osr_empty     (osr_empty),
        .tx_empty      (tx_empty),
        .isr_will_fill (isr_will_fill),
        .rx_full       (rx_full),
        .serdiv        (serdiv),
        .sercfg        (sercfg),
        .lccfg         (lccfg),
        .msb_first     (msb_first),
        .crc32         (crc32),
        .diff_en       (diff_en),
        .crc_auto      (crc_auto),
        .cfg_cnt       (cfg_cnt),
        .busy          (busy),
        .tx_pin_we     (tx_pin_we),
        .tx_line_bit   (tx_line_bit),
        .osr_shift     (osr_shift),
        .tx_auto_pull  (tx_auto_pull),
        .tx_pull       (tx_pull),
        .isr_shift     (isr_shift),
        .isr_bit       (isr_bit),
        .rx_push       (rx_push)
    );

    reg f_past_valid = 1'b0;
    always @(posedge clk) f_past_valid <= 1'b1;
    always @* if (!f_past_valid) assume(rst);

    // Track 1-bit NRZ TX started with SERDIV == 0
    reg tx1_pend = 1'b0;

    always @* begin
        if (!busy) begin
            assert(!tx_pin_we);
            assert(!osr_shift);
            assert(!isr_shift);
            assert(!tx_pull);
            assert(!rx_push);
        end
        if (tx_pull) assert(!tx_empty);
        if (rx_push) assert(!rx_full && isr_will_fill);
    end

    always @(posedge clk) begin
        if (rst) begin
            tx1_pend <= 1'b0;
        end else begin
            tx1_pend <= start && start_tx && !start_rx && (start_cnt == 5'd1) &&
                        (serdiv == 16'd0) && !lccfg[0] && (lccfg[3:1] == 3'd0) &&
                        !sercfg[3] && !lccfg_we && !sercfg_we &&
                        !(lccfg[8] && (start_op == 2'd1) && !tx_empty);
        end

        if (f_past_valid && $past(rst)) begin
            assert(busy   == 1'b0);
            assert(serdiv == 16'd0);
            assert(sercfg == 16'd0);
            assert(lccfg  == 16'd0);
        end

        if (f_past_valid && !$past(rst)) begin
            // cdr_rst in stream mode clears busy when not starting
            if ($past(cdr_rst && lccfg[8] && !start))
                assert(!busy);

            // SERDIV==0 1-bit NRZ TX completes in 1 active tick (2 cycles from start)
            if ($past(tx1_pend) &&
                !$past(start) && !$past(lccfg[0]) && ($past(lccfg[3:1]) == 3'd0) &&
                !$past(sercfg[3]) && !($past(lccfg[8]) && !$past(tx_empty)))
                assert(!busy);
        end

        cover(!rst && tx_pull);
        cover(!rst && rx_push);
        cover(!rst && lccfg[0] && tx_pin_we);
        cover(!rst && lccfg[3:1] == 3'd5 && tx_pin_we);
    end
endmodule
