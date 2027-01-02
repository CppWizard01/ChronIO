`default_nettype none

module shift_formal (
    input wire        clk,
    input wire        rst,
    input wire        osr_msb_first,
    input wire        isr_msb_first,
    input wire        osr_load,
    input wire [15:0] osr_load_data,
    input wire        osr_autopull,
    input wire [15:0] osr_autopull_data,
    input wire        osr_shift,
    input wire        isr_load,
    input wire [15:0] isr_load_data,
    input wire        isr_clear,
    input wire        isr_shift,
    input wire [15:0] isr_in_data,
    input wire [4:0]  osr_cnt,
    input wire [4:0]  isr_cnt
);
    wire [15:0] osr;
    wire [15:0] isr;
    wire [15:0] isr_next;
    wire        isr_next_full;
    wire        osr_empty;
    wire        isr_full;

    chronio_shift dut (
        .clk               (clk),
        .rst               (rst),
        .osr_msb_first     (osr_msb_first),
        .isr_msb_first     (isr_msb_first),
        .osr_load          (osr_load),
        .osr_load_data     (osr_load_data),
        .osr_autopull      (osr_autopull),
        .osr_autopull_data (osr_autopull_data),
        .osr_shift         (osr_shift),
        .isr_load          (isr_load),
        .isr_load_data     (isr_load_data),
        .isr_clear         (isr_clear),
        .isr_shift         (isr_shift),
        .isr_in_data       (isr_in_data),
        .osr_cnt           (osr_cnt),
        .isr_cnt           (isr_cnt),
        .osr               (osr),
        .isr               (isr),
        .isr_next          (isr_next),
        .isr_next_full     (isr_next_full),
        .osr_empty         (osr_empty),
        .isr_full          (isr_full)
    );

    reg f_past_valid = 1'b0;
    always @(posedge clk) f_past_valid <= 1'b1;
    always @* begin
        if (!f_past_valid) assume(rst);
        assume(osr_cnt >= 5'd1 && osr_cnt <= 5'd16);
        assume(isr_cnt >= 5'd1 && isr_cnt <= 5'd16);
    end

    // Simple golden reference model
    function automatic [4:0] sat16(input [4:0] a, input [4:0] b);
        reg [5:0] s;
        begin
            s = {1'b0, a} + {1'b0, b};
            sat16 = (s >= 6'd16) ? 5'd16 : s[4:0];
        end
    endfunction

    function automatic [15:0] sh_out(input [15:0] x, input [4:0] cnt, input msb_en);
        begin
            if (cnt >= 5'd16)
                sh_out = 16'd0;
            else if (msb_en)
                sh_out = x << cnt[3:0];
            else
                sh_out = x >> cnt[3:0];
        end
    endfunction

    function automatic [15:0] sh_in(input [15:0] cur, input [15:0] din, input [4:0] cnt, input msb_en);
        reg [15:0] mask;
        reg [15:0] bits;
        begin
            mask = (cnt >= 5'd16) ? 16'hFFFF : ((16'd1 << cnt[3:0]) - 16'd1);
            bits = din & mask;
            if (msb_en)
                sh_in = sh_out(cur, cnt, 1'b1) | bits;
            else
                sh_in = sh_out(cur, cnt, 1'b0) | ((cnt >= 5'd16) ? bits : (bits << (5'd16 - cnt)));
        end
    endfunction

    reg [15:0] ref_osr = 16'd0;
    reg [15:0] ref_isr = 16'd0;
    reg [4:0]  ref_osr_used   = 5'd16;
    reg [4:0]  ref_isr_filled = 5'd0;

    always @(posedge clk) begin
        if (rst) begin
            ref_osr        <= 16'd0;
            ref_isr        <= 16'd0;
            ref_osr_used   <= 5'd16;
            ref_isr_filled <= 5'd0;
        end else begin
            // OSR priority: osr_shift > osr_autopull > osr_load
            if (osr_shift) begin
                ref_osr      <= sh_out(osr_autopull ? osr_autopull_data : ref_osr, osr_cnt, osr_msb_first);
                ref_osr_used <= sat16(osr_autopull ? 5'd0 : ref_osr_used, osr_cnt);
            end else if (osr_autopull) begin
                ref_osr      <= osr_autopull_data;
                ref_osr_used <= 5'd0;
            end else if (osr_load) begin
                ref_osr      <= osr_load_data;
                ref_osr_used <= 5'd0;
            end

            // ISR priority: isr_clear > isr_load > isr_shift
            if (isr_clear) begin
                ref_isr        <= 16'd0;
                ref_isr_filled <= 5'd0;
            end else if (isr_load) begin
                ref_isr        <= isr_load_data;
                ref_isr_filled <= 5'd0;
            end else if (isr_shift) begin
                ref_isr        <= sh_in(ref_isr, isr_in_data, isr_cnt, isr_msb_first);
                ref_isr_filled <= sat16(ref_isr_filled, isr_cnt);
            end
        end
    end

    always @(posedge clk) begin
        if (f_past_valid) begin
            assert(osr           == ref_osr);
            assert(isr           == ref_isr);
            assert(osr_empty     == (ref_osr_used == 5'd16));
            assert(isr_full      == (ref_isr_filled == 5'd16));
            assert(isr_next      == sh_in(ref_isr, isr_in_data, isr_cnt, isr_msb_first));
            assert(isr_next_full == (sat16(ref_isr_filled, isr_cnt) == 5'd16));
        end

        cover(!rst && osr_shift && osr_autopull && osr_msb_first);
        cover(!rst && isr_shift && !isr_msb_first && isr_next_full);
        cover(!rst && isr_shift && isr_msb_first && isr_cnt == 5'd8);
    end
endmodule
