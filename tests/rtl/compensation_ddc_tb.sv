`timescale 1ns/1ps
module compensation_ddc_tb;
    reg clk = 0;
    always #5 clk = !clk;
    reg rst = 1, run = 0, set_stb = 0;
    reg [7:0] set_addr = 0;
    reg [31:0] set_data = 0;
    wire active, wideband_active;
    reg wideband_enable = 0;

    ddc_chain #(.BASE(0), .NEW_HB_DECIM(1), .DEVICE("7SERIES"), .CIC_COMPENSATION(1), .WIDEBAND_RX(1)) dut (
        .clk(clk), .rst(rst), .clr(1'b0), .run(run),
        .set_stb(set_stb), .set_addr(set_addr), .set_data(set_data),
        .rx_fe_i(24'd0), .rx_fe_q(24'd0),
        .rx_cic_round(1'b0), .rx_cordic_round(1'b0),
        .rx_prescale_round(1'b0), .rx_output_round(1'b0),
        .wideband_enable(wideband_enable), .wideband_active(wideband_active),
        .cic_compensation_enable(1'b1), .cic_compensation_active(active)
    );

    task write_setting(input [7:0] addr, input [31:0] data);
        set_addr = addr;
        set_data = data;
        set_stb = 1;
        @(negedge clk);
        set_stb = 0;
        repeat (3) @(negedge clk);
    endtask

    initial begin
        @(negedge clk);
        rst = 0;
        write_setting(2, 513);
        if (active !== 0) $fatal(1, "R1 must bypass");
        write_setting(2, 519);
        if (active !== 1) $fatal(1, "Factory halfband must support compensation");
        run = 1;
        write_setting(2, 9);
        if (dut.cic_decim_rate !== 8'd7) $fatal(1, "Active compensation allowed a rate change");
        write_setting(4, 32'h00040000);
        if (dut.new_hb.gen_compensation.hb1_reloaded !== 0)
            $fatal(1, "Active compensation allowed halfband reload");
        run = 0;
        write_setting(4, 32'h00100000);
        if (active !== 1) $fatal(1, "Unused second halfband invalidated first halfband");
        write_setting(2, 775);
        if (active !== 0) $fatal(1, "Reloaded second halfband did not force bypass");
        write_setting(2, 519);
        if (active !== 1) $fatal(1, "Factory first halfband must remain eligible");
        write_setting(4, 32'h00040000);
        if (active !== 0) $fatal(1, "Reloaded first halfband did not force bypass");
        rst = 1;
        @(negedge clk);
        rst = 0;
        write_setting(2, 519);
        if (active !== 0) $fatal(1, "DDC reset incorrectly restored factory eligibility");
        write_setting(2, 7);
        if (active !== 1) $fatal(1, "Reloaded halfbands blocked CIC-only compensation");
        wideband_enable = 1;
        write_setting(2, 519);
        if (wideband_active !== 0) $fatal(1, "Decimated wideband request did not bypass");
        write_setting(2, 1);
        if (wideband_active !== 1 || active !== 0) $fatal(1, "Full-rate wideband did not activate");
        run = 1;
        wideband_enable = 0;
        write_setting(2, 519);
        if (dut.cic_decim_rate !== 8'd1 || wideband_active !== 1)
            $fatal(1, "Wideband mode changed during RX");
        run = 0;
        write_setting(2, 513);
        wideband_enable = 1;
        repeat (3) @(negedge clk);
        if (wideband_active !== 0) $fatal(1, "Halfband wideband request did not bypass");
        $display("D3_COMPENSATION_DDC_PASS");
        $finish;
    end
endmodule
