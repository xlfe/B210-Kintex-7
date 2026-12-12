`timescale 1ns/1ps
module halfband_impulse_tb;
    reg clk = 0;
    always #5 clk = !clk;
    reg rst = 1, nd = 0;
    reg [23:0] i = 0, q = 0;
    wire ready1, ready2, valid1, valid2;
    wire [46:0] out_i1, out_q1, out_i2, out_q2;
    integer file, index1 = 0, index2 = 0;
    halfband_impulse_dut dut (.*);

    always @(negedge clk)
        if (!rst) begin
            if (valid1) begin
                $fdisplay(file, "1,%0d,%0d,%0d", index1, $signed(out_i1), $signed(out_q1));
                index1 = index1 + 1;
            end
            if (valid2) begin
                $fdisplay(file, "2,%0d,%0d,%0d", index2, $signed(out_i2), $signed(out_q2));
                index2 = index2 + 1;
            end
        end

    initial begin
        file = $fopen("halfband-impulse.csv", "w");
        if (!file)
            $fatal(1, "Could not open halfband impulse trace");
        $fdisplay(file, "halfband,index,i,q");
        repeat (24) @(negedge clk);
        rst = 0;
        repeat (64) @(negedge clk);
        for (integer sample_no = 0; sample_no < 320; sample_no = sample_no + 1) begin
            if (!ready1 || !ready2)
                $fatal(1, "Halfband not ready for input %0d", sample_no);
            nd = 1;
            i = sample_no == 64 ? 24'd65536 : 24'd0;
            q = sample_no == 65 ? 24'd65536 : 24'd0;
            @(negedge clk);
            nd = 0;
            repeat (7) @(negedge clk);
        end
        repeat (64) @(negedge clk);
        if (index1 < 120 || index2 < 120)
            $fatal(1, "Unexpected output counts: %0d / %0d", index1, index2);
        $fclose(file);
        $display("D3_HALFBAND_IMPULSE_PASS");
        $finish;
    end

    initial begin
        #40000;
        $fatal(1, "Timeout");
    end
endmodule
