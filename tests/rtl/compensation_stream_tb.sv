`timescale 1ns/1ps
module compensation_stream_tb;
    reg clk = 0;
    always #5 clk = !clk;
    reg reset = 1, run = 0, requested_enable = 0, in_valid = 0;
    reg [7:0] cic_rate = 7;
    reg [1:0] halfband_code = 0;
    reg [23:0] in_i = 0, in_q = 0;
    wire active, out_valid;
    wire [23:0] out_i, out_q;
    b210_cic_compensation dut (.*);
    reg [107:0] rows [0:511];
    integer clock_index, tap, expected;

    task impulse_check(input integer address, input integer spacing);
        run = 1;
        for (clock_index = 0; clock_index < spacing * 11 + 5; clock_index++) begin
            in_valid = clock_index < spacing * 11 && clock_index % spacing == 0;
            in_i = clock_index == 0 ? 24'd32768 : 0;
            in_q = clock_index == 0 ? -24'sd32768 : 0;
            @(negedge clk);
            if (out_valid !== (clock_index >= 4 && clock_index < spacing * 11 + 4 &&
                               (clock_index - 4) % spacing == 0))
                $fatal(1, "Unexpected valid at clock %0d", clock_index);
            if (out_valid) begin
                tap = (clock_index - 4) / spacing;
                if (tap > 5) tap = 10 - tap;
                expected = $signed(rows[address][tap*18 +: 18]);
                if ($signed(out_i) != expected || $signed(out_q) != -expected)
                    $fatal(1, "Impulse mismatch at clock %0d for row %0d", clock_index, address);
            end
            if (clock_index == 5) begin
                requested_enable = 0;
                cic_rate = 8;
                halfband_code = 3;
            end
        end
        run = 0;
        in_valid = 0;
        @(negedge clk);
        if (out_valid || active) $fatal(1, "Unexpected activity after stopping");
    endtask

    initial begin
        $readmemh("cic_compensation.mem", rows);
        @(negedge clk);
        reset = 0;
        run = 1;
        in_valid = 1;
        in_i = 24'hdeadbe;
        in_q = 24'habcdef;
        #1;
        if (active || !out_valid || {out_i, out_q} !== {in_i, in_q})
            $fatal(1, "Default path failed to bypass");
        @(negedge clk);
        run = 0;
        requested_enable = 1;
        cic_rate = 1;
        @(negedge clk);
        if (active || !out_valid || {out_i, out_q} !== {in_i, in_q})
            $fatal(1, "R1 failed to bypass");
        cic_rate = 7;
        @(negedge clk);
        if (!active) $fatal(1, "R7 did not arm compensation");
        impulse_check(7, 7);
        cic_rate = 7;
        halfband_code = 3;
        requested_enable = 1;
        @(negedge clk);
        if (!active) $fatal(1, "R7 restart did not arm compensation");
        impulse_check(263, 28);
        $display("D3_COMPENSATION_STREAM_PASS");
        $finish;
    end
endmodule
