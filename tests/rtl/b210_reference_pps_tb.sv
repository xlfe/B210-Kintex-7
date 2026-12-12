`timescale 1ns/1ps
module b210_reference_pps_tb;
    reg clk = 0;
    always #5 clk = !clk;
    reg rst = 1, gnss_pps = 1;
    wire [63:0] period_word, age_word;
    wire healthy;

    b210_reference_pps #(.CLOCK_HZ(32)) dut (.*);

    task pulse(input integer clocks);
        gnss_pps = 1;
        repeat (3) @(negedge clk);
        gnss_pps = 0;
        repeat (clocks - 3) @(negedge clk);
    endtask

    task check(input [31:0] generation, input [31:0] period, input valid);
        if (period_word !== {generation, period} ||
            age_word[63:32] !== generation || healthy !== valid)
            $fatal(1, "period=%h age=%h healthy=%b", period_word, age_word, healthy);
    endtask

    initial begin
        repeat (4) @(negedge clk);
        rst = 0;
        repeat (12) @(negedge clk);
        check(0, 0, 0);
        gnss_pps = 0;
        repeat (8) @(negedge clk);

        pulse(31); check(1, 0, 0);
        pulse(33); check(2, 31, 0);
        pulse(32); check(3, 33, 1);
        pulse(16); check(4, 32, 1);
        pulse(32); check(5, 16, 0);
        pulse(32); check(6, 32, 0);
        pulse(32); check(7, 32, 1);

        repeat (23) @(negedge clk);
        check(7, 32, 0);
        pulse(32); check(8, 55, 0);
        pulse(32); check(9, 32, 0);
        pulse(32); check(10, 32, 1);
        rst = 1;
        repeat (2) @(negedge clk);
        check(0, 0, 0);
        $display("C1A_REFERENCE_PPS_PASS");
        $finish;
    end

    initial begin
        #10000;
        $fatal(1, "PPS bench timed out");
    end
endmodule
