`timescale 1ns/1ps
module b210_spectrum_butterfly_tb;
    reg clk = 0;
    always #5 clk = !clk;
    reg reset = 1, in_valid = 0;
    reg signed [18:0] a_i, a_q, b_i, b_q;
    reg signed [17:0] w_i, w_q;
    wire out_valid, overflow;
    wire signed [18:0] sum_i, sum_q, diff_i, diff_q;
    b210_spectrum_butterfly dut (.*);

    reg [1:0] pending = 0;
    reg [76:0] expected [0:1];
    reg [76:0] next_result;
    integer file, count = 0;
    initial begin
        file = $fopen("vectors.txt", "r");
        if (!file) $fatal(1, "Missing vectors");
        while (!$feof(file)) begin
            @(negedge clk);
            if ($fscanf(file, "%d %d %h %h %h %h %h %h %h\n",
                        reset, in_valid, a_i, a_q, b_i, b_q, w_i, w_q, next_result) != 9)
                $fatal(1, "Invalid vector");
            @(posedge clk);
            #1;
            if (reset) begin
                pending = 0;
                if (out_valid !== 0 || overflow !== 0) $fatal(1, "Reset did not clear status");
            end else begin
                if (out_valid !== pending[1]) $fatal(1, "Wrong butterfly output timing");
                if (out_valid) begin
                    if ({overflow, sum_i, sum_q, diff_i, diff_q} !== expected[1])
                        $fatal(1, "Butterfly output mismatch at row %0d", count);
                    count++;
                end else if (overflow !== 0) $fatal(1, "Stale overflow indication");
                pending = {pending[0], in_valid};
                expected[1] = expected[0];
                expected[0] = next_result;
            end
        end
        if (count != 4100) $fatal(1, "Expected 4100 outputs, got %0d", count);
        $display("SPECTRUM_BUTTERFLY_PASS %0d outputs", count);
        $finish;
    end
endmodule
