module crc_formal (
    input wire        clk, rst,
    input wire        feed_en,
    input wire [15:0] feed_data,
    input wire [4:0]  feed_cnt,
    input wire        crc_lo_we,  crc_hi_we,
    input wire        poly_lo_we, poly_hi_we,
    input wire        exp_lo_we,  exp_hi_we,
    input wire [15:0] sfr_din,
    input wire        rst_en, rst_zero,
    input wire        chk_en,
    input wire        crc32
);
    wire [15:0] crc_lo, crc_hi, poly_lo, poly_hi, exp_lo, exp_hi;
    wire        crc_ok, crc_match;

    chronio_crc dut (.*);

    wire [31:0] crc_cur  = {crc_hi,  crc_lo};
    wire [31:0] poly_cur = {poly_hi, poly_lo};
    wire [31:0] exp_cur  = {exp_hi,  exp_lo};
    wire [31:0] rst_init = rst_zero ? 32'd0 :
                           crc32    ? 32'hFFFF_FFFF : 32'h0000_FFFF;

    // ---- Environment ----
    reg f_past_valid = 1'b0;
    always @(posedge clk) f_past_valid <= 1'b1;

    always @* begin
        if (!f_past_valid) assume (rst);
        if (feed_en)       assume (feed_cnt >= 5'd1 && feed_cnt <= 5'd16);
    end

    // ---- Golden model: reflected LFSR, 1..8 bits ----
    function automatic [31:0] crc_step_n(
        input [31:0] c_in, poly,
        input [7:0]  data,
        input [3:0]  n
    );
        reg [31:0] c;
        integer    k;
        begin
            c = {c_in[31:8], c_in[7:0] ^ (data & ~(8'hFF << n))};
            for (k = 0; k < 8; k = k + 1)
                if (k < n)
                    c = (c >> 1) ^ (c[0] ? poly : 32'd0);
            crc_step_n = c;
        end
    endfunction

    // ---- Idle tracking ----
    reg [3:0] quiet = 4'b1111;
    wire      idle  = &quiet;

    // ---- Two-stage scoreboard for short (<= 8 bit) feeds ----
    reg        s1_vld  = 1'b0, s2_vld  = 1'b0;
    reg [7:0]  s1_data = 8'd0, s2_data = 8'd0;
    reg [3:0]  s1_cnt  = 4'd0, s2_cnt  = 4'd0;
    reg [31:0] s2_crc  = 32'd0, s2_poly = 32'd0;

    always @(posedge clk) begin
        if (rst) begin
            quiet  <= 4'b1111;
            s1_vld <= 1'b0;
            s2_vld <= 1'b0;
        end else begin
            quiet <= feed_en ? 4'b0000 : {quiet[2:0], 1'b1};

            // Stage 1: accept a feed from idle
            s1_vld  <= idle && !rst_en && feed_en && feed_cnt <= 5'd8;
            s1_data <= feed_data[7:0];
            s1_cnt  <= feed_cnt[3:0];

            // Stage 2: snapshot state just before the CRC updates
            s2_vld  <= s1_vld;
            s2_data <= s1_data;
            s2_cnt  <= s1_cnt;
            s2_crc  <= crc_cur;
            s2_poly <= poly_cur;
        end
    end

    // ---- Checks ----
    always @*
        assert (crc_match == (crc32 ? crc_cur == exp_cur : crc_lo == exp_lo));

    always @(posedge clk) if (f_past_valid) begin
        if ($past(rst)) begin
            assert (crc_cur  == 32'hFFFF_FFFF);
            assert (poly_cur == 32'd0);
            assert (exp_cur  == 32'd0);
            assert (!crc_ok);
        end else begin
            if ($past(chk_en))
                assert (crc_ok == $past(crc_match));
            if ($past(idle && rst_en))
                assert (crc_cur == $past(rst_init));
            if (s2_vld)
                assert (crc_cur == crc_step_n(s2_crc, s2_poly, s2_data, s2_cnt));
        end
    end

    // ---- Reachability ----
    always @(posedge clk) if (!rst) begin
        cover (crc_ok && crc32  && crc_cur != 32'd0 && crc_cur != 32'hFFFF_FFFF);
        cover (crc_ok && !crc32 && crc_lo  != 16'd0 && crc_lo  != 16'hFFFF);
        cover (s2_vld && s2_cnt == 4'd8 && s2_poly != 32'd0);
        cover (idle && !rst_en && feed_en && feed_cnt == 5'd16);
    end
endmodule