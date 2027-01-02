// Two-chip asynchronous clock-drift testbench for ChronIO.
// Instantiates two unmodified frozen `tt_um_chronio` ASICs with independent
// clocks (`clk_a`, `clk_b`), resets, Host SPI interfaces, and switchable
// pin-to-pin protocol wiring (`bus_mode`).
`timescale 1ps/1ps

module tb_two_chip (
    input  wire       clk_a,
    input  wire       rst_n_a,
    input  wire       ena_a,
    input  wire [7:0] ui_in_a,
    input  wire [7:0] uio_in_a,
    output wire [7:0] uo_out_a,
    output wire [7:0] uio_out_a,
    output wire [7:0] uio_oe_a,

    input  wire       clk_b,
    input  wire       rst_n_b,
    input  wire       ena_b,
    input  wire [7:0] ui_in_b,
    input  wire [7:0] uio_in_b,
    output wire [7:0] uo_out_b,
    output wire [7:0] uio_out_b,
    output wire [7:0] uio_oe_b,

    // 0: isolated (SPI load / reset)
    // 1: UART full-duplex (A.uo[2]<->B.ui[3], B.uo[2]<->A.ui[3])
    // 2: SPI0 A->B (MOSI uo[2]->ui[4], SCK uo[3]->ui[5], CS uo[4]->ui[6], MISO B.uo[2]->A.ui[3])
    // 3: I2C open-drain wired-AND A<->B (uio[0]=SDA, uio[1]=SCL)
    // 4: USB LS A->B (D+ uo[2]->ui[3], D- uo[3]->ui[4])
    // 5: CAN 2.0A A->B (TX uo[2]->RX ui[3])
    input  wire [2:0] bus_mode,
    output wire       sda_bus,
    output wire       scl_bus
);
    // Open-drain wired-AND bus with external pull-ups
    assign sda_bus = !((uio_oe_a[0] && !uio_out_a[0]) || (uio_oe_b[0] && !uio_out_b[0]));
    assign scl_bus = !((uio_oe_a[1] && !uio_out_a[1]) || (uio_oe_b[1] && !uio_out_b[1]));

    reg [7:0] chip_ui_a;
    reg [7:0] chip_ui_b;
    reg [7:0] chip_uio_a;
    reg [7:0] chip_uio_b;

    always @(*) begin
        // Always keep Host SPI pins ui[2:0] directly driven by each chip's host controller.
        chip_ui_a  = ui_in_a;
        chip_ui_b  = ui_in_b;
        chip_uio_a = uio_in_a;
        chip_uio_b = uio_in_b;

        case (bus_mode)
            3'd1: begin // UART full-duplex
                chip_ui_b[3] = uo_out_a[2];
                chip_ui_a[3] = uo_out_b[2];
            end
            3'd2: begin // SPI0 A (controller) -> B (ext_clk target)
                chip_ui_b[4] = uo_out_a[2]; // MOSI
                chip_ui_b[5] = uo_out_a[3]; // SCK
                chip_ui_b[6] = uo_out_a[4]; // CS_n
                chip_ui_a[3] = uo_out_b[2]; // optional MISO
            end
            3'd3: begin // I2C open-drain wired-AND
                chip_uio_a[0] = sda_bus;
                chip_uio_a[1] = scl_bus;
                chip_uio_b[0] = sda_bus;
                chip_uio_b[1] = scl_bus;
            end
            3'd4: begin // USB LS differential A -> B
                chip_ui_b[3] = uo_out_a[2]; // D+
                chip_ui_b[4] = uo_out_a[3]; // D-
            end
            3'd5: begin // CAN 2.0A A -> B
                chip_ui_b[3] = uo_out_a[2]; // CAN_TX -> CAN_RX
            end
            default: begin
            end
        endcase
    end

    tt_um_chronio u_a (
        .ui_in  (chip_ui_a),
        .uo_out (uo_out_a),
        .uio_in (chip_uio_a),
        .uio_out(uio_out_a),
        .uio_oe (uio_oe_a),
        .ena    (ena_a),
        .clk    (clk_a),
        .rst_n  (rst_n_a)
    );

    tt_um_chronio u_b (
        .ui_in  (chip_ui_b),
        .uo_out (uo_out_b),
        .uio_in (chip_uio_b),
        .uio_out(uio_out_b),
        .uio_oe (uio_oe_b),
        .ena    (ena_b),
        .clk    (clk_b),
        .rst_n  (rst_n_b)
    );
endmodule
