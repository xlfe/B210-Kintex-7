`timescale 1ns/1ps
module compensation_bank_tb;
    reg clk = 0;
    always #5 clk = !clk;
    reg reset = 1, run = 0, requested_enable = 0;
    reg [7:0] cic_rate = 0;
    reg [1:0] halfband_code = 0;
    wire active;
    wire [107:0] coefficients;
    b210_cic_compensation_bank dut (.*);

    reg [107:0] expected [0:511];
    reg [107:0] held;
    initial begin
        $readmemh("cic_compensation.mem", expected);
        repeat (2) @(negedge clk);
        reset = 0;
        for (integer mode = 0; mode < 4; mode = mode + 1) begin
            halfband_code = mode[1:0];
            for (integer rate = 0; rate <= 255; rate = rate + 1) begin
                cic_rate = rate[7:0];
                requested_enable = 1;
                @(negedge clk);
                if (active !== (rate >= 2 && rate <= 128))
                    $fatal(1, "Incorrect active flag for rate %0d mode %0d", rate, mode);
                if (active && coefficients !== expected[
                        ((mode == 3 ? 2 : mode == 2 ? 1 : 0) * 128) + (rate % 128)])
                    $fatal(1, "Wrong coefficient row for rate %0d mode %0d", rate, mode);
                if (!active && coefficients !== 0)
                    $fatal(1, "Unexpected coefficient row for unsupported rate %0d", rate);
            end
        end
        cic_rate = 7;
        @(negedge clk);
        held = coefficients;
        run = 1;
        cic_rate = 20;
        halfband_code = 0;
        requested_enable = 0;
        repeat (4) @(negedge clk);
        if (!active || coefficients !== held)
            $fatal(1, "Changed coefficients during an active stream");
        run = 0;
        @(negedge clk);
        if (active || coefficients !== expected[20])
            $fatal(1, "Stopped-stream settings were not captured");
        reset = 1;
        @(negedge clk);
        if (active || coefficients !== 0)
            $fatal(1, "Reset did not restore the bypass");
        $display("D3_COEFFICIENT_BANK_PASS");
        $finish;
    end
endmodule
