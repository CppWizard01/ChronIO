module alu_formal (
    input wire [3:0]  fn,
    input wire [15:0] a,
    input wire [15:0] b,
    input wire        cin
);
    localparam [3:0]
        ADD = 4'd0,  SUB = 4'd1,  ADC = 4'd2,  SBC   = 4'd3,
        AND = 4'd4,  OR  = 4'd5,  XOR = 4'd6,  SHL   = 4'd7,
        SHR = 4'd8,  ASR = 4'd9,  ROL = 4'd10, ROR   = 4'd11,
        CMP = 4'd12, TST = 4'd13, PAR = 4'd14, BREV8 = 4'd15;

    wire [15:0] y;
    wire        z, cout, we;

    chronio_alu dut (
        .fn(fn), .a(a), .b(b), .cin(cin),
        .y(y), .z(z), .cout(cout), .we(we)
    );

    // Reference model
    wire [3:0] sh = b[3:0];
    reg [15:0] ref_y;
    reg        ref_cout;
    integer    i;

    wire ref_we = (fn != CMP) && (fn != TST);

    always @* begin
        ref_y    = 16'd0;
        ref_cout = cin;   // only arithmetic ops change carry

        case (fn)
            // 17-bit result: the top bit is carry (add) or borrow (sub)
            ADD: {ref_cout, ref_y} = a + b;
            ADC: {ref_cout, ref_y} = a + b + cin;
            SUB, CMP: {ref_cout, ref_y} = a - b;
            SBC: {ref_cout, ref_y} = a - b - cin;

            AND, TST: ref_y = a & b;
            OR: ref_y = a | b;
            XOR: ref_y = a ^ b;

            SHL: ref_y = a << sh;
            SHR: ref_y = a >> sh;
            ASR: ref_y = $signed(a) >>> sh;
            ROL: ref_y = ({a, a} << sh) >> 16;
            ROR: ref_y = {a, a} >> sh;

            PAR: ref_y[0] = ^a;
            BREV8: for (i = 0; i < 8; i = i + 1) ref_y[i] = a[7 - i];
        endcase
    end

    // Checks
    always @* begin
        assert (y == ref_y);
        assert (z == (ref_y == 16'd0));
        assert (cout == ref_cout);
        assert (we == ref_we);

        // Borrow, stated independently of the subtractor
        if (fn == SUB || fn == CMP)
            assert (cout == (a < b));
    end

    // Reachability
    always @* begin
        cover (fn == SUB   && cout);
        cover (fn == SBC   && cin && cout);
        cover (fn == ASR   && a[15] && sh == 4'd4);
        cover (fn == ROL   && sh == 4'd5 && y != a);
        cover (fn == CMP   && z && !we);
        cover (fn == BREV8 && y == 16'h00C3);
    end
endmodule