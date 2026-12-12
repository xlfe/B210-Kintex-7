`timescale 1ns/1ps
module compensation_fir_tb;
    reg clk = 0;
    always #5 clk = !clk;
    reg reset = 1, in_valid = 0;
    reg signed [23:0] in_sample = 0;
    reg [107:0] coefficients = 0;
    wire out_valid;
    wire signed [23:0] out_sample;
    reg [3:0] valid_delay = 0;
    reg [23:0] result_delay [0:3];
    reg [23:0] expected;
    integer file, fields, rows = 0, outputs = 0;
    b210_cic_compensation_fir dut (.*);

    initial begin
        file = $fopen("vectors.txt", "r");
        if (!file)
            $fatal(1, "Could not open vectors");
        while (!$feof(file)) begin
            @(negedge clk);
            fields = $fscanf(file, "%d %d %h %h %h\n", reset, in_valid,
                             coefficients, in_sample, expected);
            if (fields != 5)
                $fatal(1, "Bad vector at row %0d", rows);
            @(posedge clk);
            #1;
            if (reset) begin
                if (out_valid)
                    $fatal(1, "Valid was not cleared on reset");
                valid_delay = 0;
            end else begin
                if (out_valid !== valid_delay[3])
                    $fatal(1, "Wrong FIR latency at row %0d", rows);
                if (out_valid && out_sample !== result_delay[3])
                    $fatal(1, "Wrong FIR code at row %0d: %h expected %h",
                           rows, out_sample, result_delay[3]);
                if (out_valid)
                    outputs = outputs + 1;
                valid_delay = {valid_delay[2:0], in_valid};
                for (integer n = 3; n > 0; n = n - 1)
                    result_delay[n] = result_delay[n-1];
                result_delay[0] = expected;
            end
            rows = rows + 1;
        end
        if (outputs != 381 * 65)
            $fatal(1, "Incomplete scoreboard: %0d valid outputs", outputs);
        $display("D3_FIR_RTL_PASS rows=%0d outputs=%0d", rows, outputs);
        $finish;
    end
endmodule
