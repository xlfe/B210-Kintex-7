`timescale 1ns/1ps
module wideband_sweep_tb;
    reg clk = 0;
    always #8.928571 clk = !clk;
    reg rst = 1, run = 0, set_stb = 0;
    reg [7:0] set_addr = 0;
    reg [31:0] set_data = 0;
    reg signed [23:0] rx_i = 0, rx_q = 0;
    reg enabled;
    wire active, strobe;
    wire [31:0] sample;
    localparam real TAU = 6.283185307179586;

    vendor_chains_dut dut (
        .clk(clk), .rst(rst), .run(run), .set_stb(set_stb),
        .set_addr(set_addr), .set_data(set_data),
        .rx_cic_round(1'b0), .tx_cic_round(1'b0), .rx_cordic_round(1'b0),
        .rx_prescale_round(1'b0), .rx_output_round(1'b0),
        .cic_compensation_enable(1'b0), .cic_compensation_active(),
        .wideband_enable(enabled), .wideband_active(active),
        .rx_i(rx_i), .rx_q(rx_q), .tx_sample(32'd0),
        .rx_sample(sample), .rx_strobe(strobe)
    );

    task setting(input [7:0] addr, input [31:0] value);
        set_addr = addr;
        set_data = value;
        set_stb = 1;
        @(negedge clk);
        set_stb = 0;
        @(negedge clk);
    endtask

    task measure(input integer centi_fs);
        integer cycle, i_code, q_code;
        real phase, sum_i, sum_q;
        run = 0;
        rst = 1;
        repeat (8) @(negedge clk);
        rst = 0;
        setting(0, 0);
        setting(1, 65536);
        setting(2, 1);
        repeat (2) @(negedge clk);
        if (active !== enabled) $fatal(1, "Unexpected wideband state");
        sum_i = 0.0;
        sum_q = 0.0;
        run = 1;
        for (cycle = 0; cycle < 228; cycle++) begin
            phase = TAU * centi_fs * cycle / 100.0;
            rx_i = $rtoi(1048576.0 * $cos(phase));
            rx_q = $rtoi(1048576.0 * $sin(phase));
            @(posedge clk);
            #1;
            if (cycle >= 128) begin
                if (strobe !== 1 || ^sample === 1'bx)
                    $fatal(1, "Full-rate output lost valid data at cycle %0d", cycle);
                i_code = $signed(sample[31:16]);
                q_code = $signed(sample[15:0]);
                sum_i = sum_i + i_code * $cos(phase) + q_code * $sin(phase);
                sum_q = sum_q + q_code * $cos(phase) - i_code * $sin(phase);
            end
            @(negedge clk);
        end
        $display("D4_EDGE %0d %0d %0.9f %0.9f", enabled, centi_fs, sum_i/100.0, sum_q/100.0);
    endtask

    initial begin
        enabled = $test$plusargs("wideband_rx");
        @(negedge clk);
        measure(0);
        measure(-49);
        measure(-42);
        measure(-25);
        measure(25);
        measure(42);
        measure(49);
        $display("D4_EDGE_PASS");
        $finish;
    end
endmodule
