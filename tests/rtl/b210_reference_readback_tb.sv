`timescale 1ns/1ps
module b210_reference_readback_tb;
    reg bus_clk = 0, radio_clk = 0;
    bit swapped = $test$plusargs("swap_clocks");
    always #(swapped ? 7 : 5) bus_clk = !bus_clk;
    always #(swapped ? 5 : 7) radio_clk = !radio_clk;
    reg bus_rst = 1, radio_rst = 1;
    reg [63:0] reference_period_word = 0;
    reg reference_healthy = 0;
    wire [63:0] radio_period_word;
    wire radio_healthy;
    b210_reference_readback #(.REFRESH_BITS(4)) dut (.*);

    task propagate(input [63:0] expected, input healthy);
        repeat (100) @(negedge radio_clk);
        if (radio_period_word !== expected || radio_healthy !== healthy)
            $fatal(1, "readback period=%h health=%b, expected %h / %b",
                   radio_period_word, radio_healthy, expected, healthy);
    endtask

    initial begin
        repeat (15) @(negedge bus_clk);
        bus_rst = 0;
        @(negedge radio_clk);
        radio_rst = 0;
        propagate(0, 0);
        @(negedge bus_clk);
        reference_period_word = {32'd5, 32'd100000003};
        reference_healthy = 1;
        propagate({32'd5, 32'd100000003}, 1);
        @(negedge bus_clk);
        reference_healthy = 0;
        propagate({32'd5, 32'd100000003}, 0);
        @(negedge bus_clk);
        reference_period_word = {32'd8, 32'd99999996};
        reference_healthy = 1;
        propagate({32'd8, 32'd99999996}, 1);

        @(negedge radio_clk);
        radio_rst = 1;
        repeat (20) @(negedge radio_clk);
        if (radio_period_word !== 0 || radio_healthy !== 0)
            $fatal(1, "radio reset did not invalidate published readback");
        radio_rst = 0;
        propagate({32'd8, 32'd99999996}, 1);
        $display("C1A_REFERENCE_READBACK_PASS swapped=%0d", swapped);
        $finish;
    end

    initial begin
        #16000;
        $fatal(1, "reference readback bench timed out");
    end
endmodule
