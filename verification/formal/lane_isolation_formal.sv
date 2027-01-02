`default_nettype none

module lane_isolation_formal (
    input  wire        clk,
    input  wire        rst,

    // --- Section A: Regfile non-interference ---
    input  wire [1:0]  rf_rd_lane,
    input  wire [2:0]  rf_rs_addr,
    input  wire [2:0]  rf_rt_addr,
    input  wire        rf_wr_en,
    input  wire [1:0]  rf_wr_lane,
    input  wire [2:0]  rf_wr_addr,
    input  wire [15:0] rf_wr_data,

    // --- Section B: Twin-instance 4-lane GPIO non-interference ---
    input  wire [7:0]  ui_in,
    input  wire [7:0]  uio_in,
    input  wire        spi_miso,
    input  wire        spi_miso_oe,
    input  wire        host_irq,
    input  wire [15:0] v_lane_out,
    input  wire [15:0] v_lane_dir,
    input  wire [15:0] agg_out_a0, agg_out_a1, agg_out_a2, agg_out_a3,
    input  wire [15:0] agg_dir_a0, agg_dir_a1, agg_dir_a2, agg_dir_a3,
    input  wire [15:0] agg_out_b0, agg_out_b1, agg_out_b2, agg_out_b3,
    input  wire [15:0] agg_dir_b0, agg_dir_b1, agg_dir_b2, agg_dir_b3,

    // --- Section C: Per-lane Context isolation ---
    input  wire        ctx_slot_en,
    input  wire        ctx_commit,
    input  wire        ctx_cfg_en_we,
    input  wire        ctx_cfg_en,
    input  wire        ctx_cfg_halt_we,
    input  wire        ctx_cfg_halt,
    input  wire        ctx_cfg_pc_we,
    input  wire [9:0]  ctx_cfg_pc,
    input  wire        ctx_br_en,
    input  wire [9:0]  ctx_br_pc,
    input  wire        ctx_call_en,
    input  wire [9:0]  ctx_call_pc,
    input  wire        ctx_ret_en,
    input  wire        ctx_halt_en,
    input  wire        ctx_loop_we,
    input  wire [9:0]  ctx_loop_len,
    input  wire [15:0] ctx_loop_cnt,
    input  wire        ctx_z_we,
    input  wire        ctx_z_in,
    input  wire        ctx_c_we,
    input  wire        ctx_c_in,
    input  wire        ctx_t_we,
    input  wire        ctx_t_in,
    input  wire [4:0]  ctx_dly_din,
    input  wire        ctx_late_set
);
    reg f_past_valid = 1'b0;
    always @(posedge clk) f_past_valid <= 1'b1;
    always @* if (!f_past_valid) assume(rst);

    // =========================================================================
    // Section A: Per-Lane Register-Bank Non-Interference (chronio_regfile)
    // =========================================================================
    (* anyconst *) reg [1:0] victim_lane;
    (* anyconst *) reg [2:0] victim_reg;

    wire [15:0] rf_rs_val, rf_rt_val, rf_x_val, rf_y_val;

    chronio_regfile u_rf (
        .clk     (clk),
        .rst     (rst),
        .rd_lane (rf_rd_lane),
        .rs_addr (rf_rs_addr),
        .rt_addr (rf_rt_addr),
        .wr_en   (rf_wr_en),
        .wr_lane (rf_wr_lane),
        .wr_addr (rf_wr_addr),
        .wr_data (rf_wr_data),
        .rs_val  (rf_rs_val),
        .rt_val  (rf_rt_val),
        .x_val   (rf_x_val),
        .y_val   (rf_y_val)
    );

    reg [15:0] ghost_victim_val = 16'h0000;
    always @(posedge clk) begin
        if (rst) begin
            ghost_victim_val <= 16'h0000;
        end else if (rf_wr_en && rf_wr_lane == victim_lane && rf_wr_addr == victim_reg) begin
            ghost_victim_val <= rf_wr_data;
        end
    end

    always @(posedge clk) begin
        if (f_past_valid && !rst) begin
            if (rf_rd_lane == victim_lane && rf_rs_addr == victim_reg)
                assert(rf_rs_val == ghost_victim_val);
            if (rf_rd_lane == victim_lane && rf_rt_addr == victim_reg)
                assert(rf_rt_val == ghost_victim_val);
            if (rf_rd_lane == victim_lane && victim_reg == 3'd6)
                assert(rf_x_val == ghost_victim_val);
            if (rf_rd_lane == victim_lane && victim_reg == 3'd7)
                assert(rf_y_val == ghost_victim_val);

            // Reachability: aggressor writes while victim holds non-zero value and reads back intact.
            cover(rf_wr_en && rf_wr_lane != victim_lane && ghost_victim_val != 16'h0000 &&
                  rf_rd_lane == victim_lane && rf_rs_addr == victim_reg && rf_rs_val == ghost_victim_val);
        end
    end

    // =========================================================================
    // Section B: Twin-Instance 4-Lane GPIO Non-Interference & Open-Drain Safety
    // =========================================================================
    (* anyconst *) reg [1:0] v_lane;
    (* anyconst *) reg [7:0] v_uo_mask;
    (* anyconst *) reg [7:0] v_uio_mask;

    always @* begin
        // uo[1:0] are Host SPI MISO / IRQ, not owned exclusively by a lane.
        assume(v_uo_mask[1:0] == 2'b00);
    end

    wire [15:0] la_out_0 = (v_lane == 2'd0) ? v_lane_out : agg_out_a0;
    wire [15:0] la_out_1 = (v_lane == 2'd1) ? v_lane_out : agg_out_a1;
    wire [15:0] la_out_2 = (v_lane == 2'd2) ? v_lane_out : agg_out_a2;
    wire [15:0] la_out_3 = (v_lane == 2'd3) ? v_lane_out : agg_out_a3;

    wire [15:0] la_dir_0 = (v_lane == 2'd0) ? v_lane_dir : agg_dir_a0;
    wire [15:0] la_dir_1 = (v_lane == 2'd1) ? v_lane_dir : agg_dir_a1;
    wire [15:0] la_dir_2 = (v_lane == 2'd2) ? v_lane_dir : agg_dir_a2;
    wire [15:0] la_dir_3 = (v_lane == 2'd3) ? v_lane_dir : agg_dir_a3;

    wire [15:0] lb_out_0 = (v_lane == 2'd0) ? v_lane_out : agg_out_b0;
    wire [15:0] lb_out_1 = (v_lane == 2'd1) ? v_lane_out : agg_out_b1;
    wire [15:0] lb_out_2 = (v_lane == 2'd2) ? v_lane_out : agg_out_b2;
    wire [15:0] lb_out_3 = (v_lane == 2'd3) ? v_lane_out : agg_out_b3;

    wire [15:0] lb_dir_0 = (v_lane == 2'd0) ? v_lane_dir : agg_dir_b0;
    wire [15:0] lb_dir_1 = (v_lane == 2'd1) ? v_lane_dir : agg_dir_b1;
    wire [15:0] lb_dir_2 = (v_lane == 2'd2) ? v_lane_dir : agg_dir_b2;
    wire [15:0] lb_dir_3 = (v_lane == 2'd3) ? v_lane_dir : agg_dir_b3;

    // Disjoint pin ownership: aggressor lanes do not drive victim's masked uo/uio pins.
    always @* begin
        if (v_lane != 2'd0) begin
            assume((agg_out_a0[7:0] & v_uo_mask) == 8'h00);
            assume((agg_out_b0[7:0] & v_uo_mask) == 8'h00);
            assume((agg_dir_a0[7:0] & v_uio_mask) == 8'h00);
            assume((agg_dir_b0[7:0] & v_uio_mask) == 8'h00);
        end
        if (v_lane != 2'd1) begin
            assume((agg_out_a1[7:0] & v_uo_mask) == 8'h00);
            assume((agg_out_b1[7:0] & v_uo_mask) == 8'h00);
            assume((agg_dir_a1[7:0] & v_uio_mask) == 8'h00);
            assume((agg_dir_b1[7:0] & v_uio_mask) == 8'h00);
        end
        if (v_lane != 2'd2) begin
            assume((agg_out_a2[7:0] & v_uo_mask) == 8'h00);
            assume((agg_out_b2[7:0] & v_uo_mask) == 8'h00);
            assume((agg_dir_a2[7:0] & v_uio_mask) == 8'h00);
            assume((agg_dir_b2[7:0] & v_uio_mask) == 8'h00);
        end
        if (v_lane != 2'd3) begin
            assume((agg_out_a3[7:0] & v_uo_mask) == 8'h00);
            assume((agg_out_b3[7:0] & v_uo_mask) == 8'h00);
            assume((agg_dir_a3[7:0] & v_uio_mask) == 8'h00);
            assume((agg_dir_b3[7:0] & v_uio_mask) == 8'h00);
        end
    end

    wire [15:0] pins_in_a, pins_prev_a, pins_in_b, pins_prev_b;
    wire [7:0]  uo_out_a, uio_out_a, uio_oe_a;
    wire [7:0]  uo_out_b, uio_out_b, uio_oe_b;

    chronio_gpio_ctrl dut_a (
        .clk         (clk),
        .rst         (rst),
        .ui_in       (ui_in),
        .uio_in      (uio_in),
        .lane_out_0  (la_out_0), .lane_out_1 (la_out_1), .lane_out_2 (la_out_2), .lane_out_3 (la_out_3),
        .lane_dir_0  (la_dir_0), .lane_dir_1 (la_dir_1), .lane_dir_2 (la_dir_2), .lane_dir_3 (la_dir_3),
        .spi_miso    (spi_miso),
        .spi_miso_oe (spi_miso_oe),
        .host_irq    (host_irq),
        .pins_in     (pins_in_a),
        .pins_prev   (pins_prev_a),
        .uo_out      (uo_out_a),
        .uio_out     (uio_out_a),
        .uio_oe      (uio_oe_a)
    );

    chronio_gpio_ctrl dut_b (
        .clk         (clk),
        .rst         (rst),
        .ui_in       (ui_in),
        .uio_in      (uio_in),
        .lane_out_0  (lb_out_0), .lane_out_1 (lb_out_1), .lane_out_2 (lb_out_2), .lane_out_3 (lb_out_3),
        .lane_dir_0  (lb_dir_0), .lane_dir_1 (lb_dir_1), .lane_dir_2 (lb_dir_2), .lane_dir_3 (lb_dir_3),
        .spi_miso    (spi_miso),
        .spi_miso_oe (spi_miso_oe),
        .host_irq    (host_irq),
        .pins_in     (pins_in_b),
        .pins_prev   (pins_prev_b),
        .uo_out      (uo_out_b),
        .uio_out     (uio_out_b),
        .uio_oe      (uio_oe_b)
    );

    integer q;
    always @(posedge clk) begin
        if (f_past_valid) begin
            // Output non-interference across arbitrary aggressor activity on the other 3 lanes.
            assert((uo_out_a  & v_uo_mask)  == (uo_out_b  & v_uo_mask));
            assert((uio_out_a & v_uio_mask) == (uio_out_b & v_uio_mask));
            assert((uio_oe_a  & v_uio_mask) == (uio_oe_b  & v_uio_mask));

            // Input synchronizer non-interference.
            assert(pins_in_a   == pins_in_b);
            assert(pins_prev_a == pins_prev_b);

            if (!$past(rst)) begin
                // 4-lane open-drain safety: if all 4 lanes set bit q open-drain, never actively drive 1.
                for (q = 0; q < 8; q = q + 1) begin
                    if ($past(la_dir_0[q+8] && la_dir_1[q+8] && la_dir_2[q+8] && la_dir_3[q+8]))
                        assert(!(uio_oe_a[q] && uio_out_a[q]));
                end

                // Host SPI MISO & IRQ priority on uo[1:0].
                if ($past(spi_miso_oe))
                    assert(uo_out_a[0] == $past(spi_miso));
                if ($past(host_irq))
                    assert(uo_out_a[1] == 1'b1);
            end

            // Reachability: aggressors differ on unowned pins while victim drives high on its own pins.
            cover(!rst && v_uo_mask != 8'h00 && v_uio_mask != 8'h00 &&
                  uo_out_a != uo_out_b && uio_out_a != uio_out_b &&
                  (uo_out_a & v_uo_mask) != 8'h00 && (uio_out_a & v_uio_mask) != 8'h00);
        end
    end

    // =========================================================================
    // Section C: Per-Lane Context Isolation & Freeze Outside Own Slot (ctx)
    // =========================================================================
    wire [9:0] ctx_pc;
    wire       ctx_rdy, ctx_en, ctx_halt, ctx_z, ctx_c, ctx_t, ctx_late;
    wire [4:0] ctx_dly_cnt;

    chronio_ctx u_ctx (
        .clk         (clk),
        .rst         (rst),
        .slot_en     (ctx_slot_en),
        .commit      (ctx_commit),
        .cfg_en_we   (ctx_cfg_en_we),
        .cfg_en      (ctx_cfg_en),
        .cfg_halt_we (ctx_cfg_halt_we),
        .cfg_halt    (ctx_cfg_halt),
        .cfg_pc_we   (ctx_cfg_pc_we),
        .cfg_pc      (ctx_cfg_pc),
        .br_en       (ctx_br_en),
        .br_pc       (ctx_br_pc),
        .call_en     (ctx_call_en),
        .call_pc     (ctx_call_pc),
        .ret_en      (ctx_ret_en),
        .halt_en     (ctx_halt_en),
        .loop_we     (ctx_loop_we),
        .loop_len    (ctx_loop_len),
        .loop_cnt    (ctx_loop_cnt),
        .z_we        (ctx_z_we),
        .z_in        (ctx_z_in),
        .c_we        (ctx_c_we),
        .c_in        (ctx_c_in),
        .t_we        (ctx_t_we),
        .t_in        (ctx_t_in),
        .dly_din     (ctx_dly_din),
        .late_set    (ctx_late_set),
        .pc          (ctx_pc),
        .rdy         (ctx_rdy),
        .en          (ctx_en),
        .halt        (ctx_halt),
        .dly_cnt     (ctx_dly_cnt),
        .z           (ctx_z),
        .c           (ctx_c),
        .t           (ctx_t),
        .late        (ctx_late)
    );

    reg saw_call = 1'b0;
    reg [9:0] call_ret_pc = 10'd0;
    always @(posedge clk) begin
        if (rst) begin
            saw_call    <= 1'b0;
            call_ret_pc <= 10'd0;
        end else if (ctx_commit && ctx_call_en) begin
            saw_call    <= 1'b1;
            call_ret_pc <= ctx_pc + 10'd1;
        end
    end

    always @(posedge clk) begin
        if (f_past_valid && !$past(rst)) begin
            // Freeze invariant: outside this lane's own slot with no Host SPI write, all state holds.
            if ($past(!ctx_slot_en && !ctx_commit && !ctx_cfg_en_we && !ctx_cfg_halt_we &&
                      !ctx_cfg_pc_we && !ctx_t_we && !ctx_late_set)) begin
                assert(ctx_pc      == $past(ctx_pc));
                assert(ctx_en      == $past(ctx_en));
                assert(ctx_halt    == $past(ctx_halt));
                assert(ctx_dly_cnt == $past(ctx_dly_cnt));
                assert(ctx_z       == $past(ctx_z));
                assert(ctx_c       == $past(ctx_c));
                assert(ctx_t       == $past(ctx_t));
                assert(ctx_late    == $past(ctx_late));
            end

            // Sticky halt and late flags.
            if ($past(ctx_commit && ctx_halt_en && !ctx_cfg_halt_we))
                assert(ctx_halt == 1'b1);
            if ($past(ctx_late))
                assert(ctx_late == 1'b1);

            // Reachability: idle-slot hold with non-zero PC, and return-to-caller after CALL.
            cover(!rst && ctx_pc != 10'd0 && $past(!ctx_slot_en && !ctx_commit && !ctx_cfg_pc_we));
            cover(!rst && saw_call && ctx_pc == call_ret_pc && call_ret_pc != 10'd0);
        end
    end
endmodule
