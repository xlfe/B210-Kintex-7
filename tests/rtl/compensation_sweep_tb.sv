`timescale 1ns/1ps
module compensation_sweep_tb;
    reg clk = 0;
    always #5 clk = !clk;
    reg rst = 1, run = 0, set_stb = 0;
    reg [7:0] set_addr = 0;
    reg [31:0] set_data = 0;
    reg signed [23:0] rx_i = 0, rx_q = 0;
    reg enabled = 0;
    wire active, strobe;
    wire [31:0] sample;

    vendor_chains_dut dut (
        .clk(clk), .rst(rst), .run(run), .set_stb(set_stb),
        .set_addr(set_addr), .set_data(set_data),
        .rx_cic_round(1'b0), .tx_cic_round(1'b0), .rx_cordic_round(1'b0),
        .rx_prescale_round(1'b0), .rx_output_round(1'b0),
        .wideband_enable(1'b0), .wideband_active(),
        .cic_compensation_enable(enabled), .cic_compensation_active(active),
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

    task measure(input integer halfbands, input integer centi_fs);
        integer interval, count, cycles, i_code, q_code;
        real phase, power;
        run = 0;
        rst = 1;
        repeat (8) @(negedge clk);
        rst = 0;
        interval = 7 << halfbands;
        setting(0, 0);
        setting(1, 65536);
        setting(2, 7 | (halfbands == 0 ? 0 : halfbands == 1 ? 512 : 768));
        repeat (2) @(negedge clk);
        if (active !== enabled) $fatal(1, "Unexpected compensation state");
        count = 0;
        power = 0.0;
        run = 1;
        for (cycles = 0; count < 80 && cycles < 160 * interval; cycles++) begin
            phase = 6.283185307179586 * centi_fs * cycles / (100.0 * interval);
            rx_i = $rtoi(1048576.0 * $cos(phase));
            rx_q = $rtoi(1048576.0 * $sin(phase));
            @(posedge clk);
            #1;
            if (strobe) begin
                if (count >= 64) begin
                    if (^sample === 1'bx) $fatal(1, "Unknown output");
                    i_code = $signed(sample[31:16]);
                    q_code = $signed(sample[15:0]);
                    power = power + real'(i_code)*i_code + real'(q_code)*q_code;
                end
                count++;
            end
            @(negedge clk);
        end
        if (count != 80 || power <= 0.0) $fatal(1, "Incomplete tone measurement HB=%0d Fs=%0d samples=%0d power=%f", halfbands, centi_fs, count, power);
        $display("D3_EDGE %0d %0d %0d %0.9f", enabled, halfbands, centi_fs, power/16.0);
    endtask

    initial begin
        enabled = $test$plusargs("compensation");
        @(negedge clk);
        for (integer hb = 0; hb <= 2; hb++) begin
            measure(hb, 0);
            measure(hb, 21);
            measure(hb, 35);
            measure(hb, 42);
        end
        $display("D3_EDGE_PASS");
        $finish;
    end
endmodule
