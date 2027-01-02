`default_nettype none

module timebase_formal (
    input wire        clk,
    input wire        rst,
    // Global inputs
    input wire        evt_set,
    input wire        evt_clr,
    input wire [7:0]  evt_clr_mask,
    input wire [2:0]  evt_idx,
    input wire        evt_we,
    input wire [7:0]  evt_din,
    // Port inputs
    input wire [15:0] p_time_init,
    input wire        req,
    input wire        req_blk,
    input wire        req_dir,
    input wire [15:0] req_mask,
    input wire [15:0] req_val,
    input wire        tcmp_we,
    input wire [15:0] tcmp_din,
    input wire        sync_en,
    input wire [14:0] sync_offset,
    input wire        sync_tcmp,
    input wire        tstamp_we,
    input wire        tper_we,
    input wire [15:0] tper_din
);
    // Global timebase
    wire [15:0] g_time;
    wire [7:0]  evt;

    chronio_timebase_global dut_g (
        .clk          (clk),
        .rst          (rst),
        .evt_set      (evt_set),
        .evt_clr      (evt_clr),
        .evt_clr_mask (evt_clr_mask),
        .evt_idx      (evt_idx),
        .evt_we       (evt_we),
        .evt_din      (evt_din),
        .time_val     (g_time),
        .evt          (evt)
    );

    // Free-running 16-bit counter starting from any value so 0xFFFF->0x0000
    // wraparound is covered in a few cycles and proven for all seeds.
    reg [15:0] p_time = 16'd0;
    always @(posedge clk) begin
        if (rst)
            p_time <= p_time_init;
        else
            p_time <= p_time + 16'd1;
    end

    wire [15:0] tcmp;
    wire [15:0] tper;
    wire [15:0] tstamp;
    wire        at_due;
    wire        at_late;
    wire        at_busy;
    wire        at_fire;
    wire        at_wake;
    wire        at_dir;
    wire [15:0] at_mask;
    wire [15:0] at_val;

    chronio_timebase_port dut_p (
        .clk         (clk),
        .rst         (rst),
        .time_val    (p_time),
        .req         (req),
        .req_blk     (req_blk),
        .req_dir     (req_dir),
        .req_mask    (req_mask),
        .req_val     (req_val),
        .tcmp_we     (tcmp_we),
        .tcmp_din    (tcmp_din),
        .sync_en     (sync_en),
        .sync_offset (sync_offset),
        .sync_tcmp   (sync_tcmp),
        .tstamp_we   (tstamp_we),
        .tper_we     (tper_we),
        .tper_din    (tper_din),
        .tcmp        (tcmp),
        .tper        (tper),
        .tstamp      (tstamp),
        .at_due      (at_due),
        .at_late     (at_late),
        .at_busy     (at_busy),
        .at_fire     (at_fire),
        .at_wake     (at_wake),
        .at_dir      (at_dir),
        .at_mask     (at_mask),
        .at_val      (at_val)
    );

    reg f_past_valid = 1'b0;
    always @(posedge clk) f_past_valid <= 1'b1;
    always @* if (!f_past_valid) assume(rst);

    wire [15:0] delta = tcmp - p_time;

    always @* begin
        assert(at_due  == ((tcmp == p_time) || delta[15]));
        assert(at_late == (at_fire && delta[15]));
        if (at_wake)
            assert(at_busy && at_due);
    end

    always @(posedge clk) begin
        reg [7:0] ohv_p;
        reg [7:0] set_m;
        reg [7:0] clr_m;
        if (f_past_valid && $past(rst)) begin
            assert(g_time == 16'd0);
            assert(evt    == 8'd0);
            assert(tcmp   == 16'd0);
            assert(tper   == 16'd0);
            assert(tstamp == 16'd0);
            assert(at_busy == 1'b0);
        end

        if (f_past_valid && !$past(rst)) begin
            ohv_p = 8'd1 << $past(evt_idx);
            set_m = $past(evt_set) ? ohv_p : 8'd0;
            clr_m = ($past(evt_clr) ? ohv_p : 8'd0) | $past(evt_clr_mask);
            // Global: time wraps mod 2^16, evt clear-beats-set / evt_we
            assert(g_time == $past(g_time) + 16'd1);
            if ($past(evt_we))
                assert(evt == $past(evt_din));
            else
                assert(evt == (($past(evt) | set_m) & ~clr_m));

            // Port: tstamp capture
            if ($past(tstamp_we))
                assert(tstamp == $past(p_time));

            // Port: tcmp priority (tcmp_we > sync_en > wait_sync > at_fire)
            if ($past(tcmp_we))
                assert(tcmp == $past(tcmp_din));
            else if ($past(sync_en))
                assert(tcmp == (($past(sync_offset) != 15'd0)
                                ? ($past(p_time) + {1'b0, $past(sync_offset)})
                                : ($past(p_time) + $past(tper))));
            else if ($past(tstamp_we && sync_tcmp))
                assert(tcmp == $past(p_time) + $past(tper));
            else if ($past(at_fire))
                assert(tcmp == $past(tcmp) + $past(tper)); // zero-drift
            else
                assert(tcmp == $past(tcmp));
        end

        cover(f_past_valid && !$past(rst) && !rst &&
              $past(p_time) == 16'hFFFF && p_time == 16'h0000 &&
              $past(at_fire && !at_late));
        cover(!rst && at_wake);
        cover(!rst && evt_set && evt_clr && evt == 8'd0);
    end
endmodule
