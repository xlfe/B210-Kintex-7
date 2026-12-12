`timescale 1ns/1ps
module wideband_tb;
    reg clk = 0;
    always #5 clk = !clk;
    reg reset = 1, in_valid = 0;
    reg signed [23:0] input_code = 0;
    wire out_valid;
    wire signed [23:0] output_code;
    reg [5:0] pending;
    reg [23:0] expected [0:5];
    reg [23:0] next_code;
    integer file, fields, count = 0;

    b210_wideband_fir dut (.*);

    initial begin
        file = $fopen("vectors.txt", "r");
        if (!file) $fatal(1, "Cannot open vectors");
        while (!$feof(file)) begin
            @(negedge clk);
            fields = $fscanf(file, "%d %d %h %h\n", reset, in_valid, input_code, next_code);
            if (fields != 4) $fatal(1, "Invalid vector");
            @(posedge clk);
            #1;
            if (reset) begin
                pending = 0;
                if (out_valid !== 0) $fatal(1, "Valid during reset");
            end else begin
                if (out_valid !== pending[5]) $fatal(1, "Output timing mismatch");
                if (out_valid) begin
                    if (output_code !== expected[5])
                        $fatal(1, "Mismatch %d: expected %h, got %h", count, expected[5], output_code);
                    count++;
                end
                pending = {pending[4:0], in_valid};
                for (integer n = 5; n > 0; n--) expected[n] = expected[n-1];
                expected[0] = next_code;
            end
        end
        if (count != 8291) $fatal(1, "Incorrect output count %0d", count);
        $display("WIDEBAND_FIR_PASS %0d samples", count);
        $finish;
    end
endmodule
