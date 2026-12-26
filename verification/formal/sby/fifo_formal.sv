`default_nettype none

module fifo_formal (
    input wire        clk,
    input wire        rst,
    input wire        push,
    input wire        pop,
    input wire [15:0] wr_data
);
    wire [15:0] rd_data;
    wire        empty;
    wire        full;
    wire [3:0]  level;

    chronio_fifo dut (
        .clk     (clk),
        .rst     (rst),
        .pop     (pop),
        .push    (push),
        .wr_data (wr_data),
        .rd_data (rd_data),
        .empty   (empty),
        .full    (full),
        .level   (level)
    );

    reg f_past_valid = 1'b0;
    always @(posedge clk) f_past_valid <= 1'b1;
    always @* if (!f_past_valid) assume(rst);

    wire do_push = push && !full;
    wire do_pop  = pop  && !empty;

    // 2-value ordering tracker with symbolic anyconst selection
    (* anyconst *) wire [15:0] k_v1;
    (* anyconst *) wire [15:0] k_v2;
    reg        has1 = 1'b0;
    reg        has2 = 1'b0;
    reg [3:0]  cnt1 = 4'd0;
    reg [3:0]  cnt2 = 4'd0;

    always @(posedge clk) begin
        if (rst) begin
            has1 <= 1'b0;
            has2 <= 1'b0;
            cnt1 <= 4'd0;
            cnt2 <= 4'd0;
        end else begin
            // Pop check for tracked values
            if (has1 && do_pop) begin
                if (cnt1 == 4'd0) begin
                    assert(rd_data == k_v1);
                    has1 <= 1'b0;
                end else begin
                    cnt1 <= cnt1 - 4'd1;
                end
            end
            if (has2 && do_pop) begin
                if (cnt2 == 4'd0) begin
                    assert(rd_data == k_v2);
                    assert(!has1); // k_v1 must have exited before k_v2
                    has2 <= 1'b0;
                end else begin
                    cnt2 <= cnt2 - 4'd1;
                end
            end

            // Capture k_v1, then k_v2 on a later push
            if (!has1 && !has2 && do_push && wr_data == k_v1) begin
                has1 <= 1'b1;
                cnt1 <= level - (do_pop ? 4'd1 : 4'd0);
            end else if (has1 && !has2 && do_push && wr_data == k_v2) begin
                has2 <= 1'b1;
                cnt2 <= level - (do_pop ? 4'd1 : 4'd0);
            end
        end
    end

    always @(posedge clk) begin
        if (!rst) begin
            // Core invariants
            assert(level <= 4'd8);
            assert(empty == (level == 4'd0));
            assert(full  == (level == 4'd8));
            assert(!(empty && full));
        end

        if (f_past_valid && $past(rst)) begin
            assert(empty == 1'b1);
            assert(full  == 1'b0);
            assert(level == 4'd0);
        end

        if (f_past_valid && !$past(rst) && !rst) begin
            // Push on full is ignored
            if ($past(full && push && !pop))
                assert(level == 4'd8);
            // Pop on empty is ignored
            if ($past(empty && pop && !push))
                assert(level == 4'd0);
            // Simultaneous push + pop keeps level constant
            if ($past(do_push && do_pop))
                assert(level == $past(level));
            // Push only increments level
            if ($past(do_push && !do_pop))
                assert(level == $past(level) + 4'd1);
            // Pop only decrements level
            if ($past(!do_push && do_pop))
                assert(level == $past(level) - 4'd1);
        end

        cover(!rst && full);
        cover(!rst && full && push && pop);
        cover(!rst && has2 && do_pop && cnt2 == 4'd0);
    end
endmodule
