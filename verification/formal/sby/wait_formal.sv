`default_nettype none

module wait_formal (
    input wire        clk,
    input wire        rst,
    input wire        slot_en,
    input wire        wait_start,
    input wire [1:0]  mode,
    input wire [1:0]  pol,
    input wire [3:0]  src_a,
    input wire [3:0]  src_b,
    input wire        tmo_en,
    input wire        resync_tcmp,
    input wire        tmo_limit_we,
    input wire [15:0] tmo_limit_din,
    input wire [3:0]  in_base,
    input wire [15:0] serdiv,
    input wire [15:0] pins_in,
    input wire [15:0] pins_prev,
    input wire [7:0]  evt,
    input wire [7:0]  isr_lo,
    input wire        at_due,
    input wire        ser_busy,
    input wire        tx_empty,
    input wire        rx_full
);
    wire [15:0] tmo_limit;
    wire        waiting;
    wire        enter_wait;
    wire        wait_done;
    wire        tmo_flag_we;
    wire        tmo_flag_val;
    wire        timestamp_we;
    wire        resync_tcmp_en;
    wire        evt_clr_en;
    wire [2:0]  evt_clr_idx;
    wire        sync8_shift;
    wire        sync8_bit;

    chronio_wait dut (
        .clk            (clk),
        .rst            (rst),
        .slot_en        (slot_en),
        .wait_start     (wait_start),
        .mode           (mode),
        .pol            (pol),
        .src_a          (src_a),
        .src_b          (src_b),
        .tmo_en         (tmo_en),
        .resync_tcmp    (resync_tcmp),
        .tmo_limit_we   (tmo_limit_we),
        .tmo_limit_din  (tmo_limit_din),
        .in_base        (in_base),
        .serdiv         (serdiv),
        .pins_in        (pins_in),
        .pins_prev      (pins_prev),
        .evt            (evt),
        .isr_lo         (isr_lo),
        .at_due         (at_due),
        .ser_busy       (ser_busy),
        .tx_empty       (tx_empty),
        .rx_full        (rx_full),
        .tmo_limit      (tmo_limit),
        .waiting        (waiting),
        .enter_wait     (enter_wait),
        .wait_done      (wait_done),
        .tmo_flag_we    (tmo_flag_we),
        .tmo_flag_val   (tmo_flag_val),
        .timestamp_we   (timestamp_we),
        .resync_tcmp_en (resync_tcmp_en),
        .evt_clr_en     (evt_clr_en),
        .evt_clr_idx    (evt_clr_idx),
        .sync8_shift    (sync8_shift),
        .sync8_bit      (sync8_bit)
    );

    reg f_past_valid = 1'b0;
    always @(posedge clk) f_past_valid <= 1'b1;
    always @* if (!f_past_valid) assume(rst);

    always @* begin
        // Structural wait invariants
        if (enter_wait)     assert(!waiting);
        if (wait_done)      assert(waiting);
        assert(!(tmo_flag_val && timestamp_we)); // match beats timeout
        if (resync_tcmp_en) assert(timestamp_we);
        if (sync8_shift)    assert(waiting);
        if (tmo_flag_val)   assert(wait_done && tmo_flag_we);
    end

    always @(posedge clk) begin
        if (f_past_valid && $past(rst)) begin
            assert(waiting   == 1'b0);
            assert(tmo_limit == 16'd0);
        end

        if (f_past_valid && !$past(rst)) begin
            if ($past(enter_wait)) assert(waiting == 1'b1);
            if ($past(wait_done))  assert(waiting == 1'b0);
        end

        cover(!rst && enter_wait);
        cover(!rst && wait_done && !tmo_flag_val);
        cover(!rst && tmo_flag_val);
        cover(!rst && resync_tcmp_en);
        cover(!rst && sync8_shift);
    end
endmodule
