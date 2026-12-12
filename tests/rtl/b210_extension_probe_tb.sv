`timescale 1ns/1ps
module b210_extension_probe_tb;
    reg clk = 0;
    always #5 clk = !clk;
    reg reset = 1, renew = 0, stop = 0, event_valid = 0, ready = 0;
    reg [63:0] timestamp = 64'hfedcba9801234567;
    reg [31:0] payload = 32'h74736574;
    wire active, valid, last;
    wire [31:0] dropped;
    wire [63:0] data;

    b210_extension_probe #(.LEASE_CYCLES(4)) dut (
        .clk(clk), .reset(reset), .renew(renew), .stop(stop),
        .event_valid(event_valid), .event_timestamp(timestamp),
        .event_payload(payload), .active(active), .dropped(dropped),
        .out_data(data), .out_last(last), .out_valid(valid), .out_ready(ready)
    );

    task check_beat(input [63:0] expected, input packet_end);
        if (!valid || data !== expected || last !== packet_end)
            $fatal(1, "beat mismatch: %h last=%b valid=%b", data, last, valid);
        @(negedge clk);
    endtask

    initial begin
        repeat (2) @(negedge clk);
        reset = 0;
        event_valid = 1;
        @(negedge clk);
        if (active || valid || dropped != 0)
            $fatal(1, "probe accepted an event without a lease");
        renew = 1;
        @(negedge clk);
        renew = 0;
        payload = 32'hdeadbeef;
        repeat (2)
            check_beat(64'h20000018000000c0, 0);
        event_valid = 0;
        repeat (4)
            check_beat(64'h20000018000000c0, 0);
        if (active || dropped != 2)
            $fatal(1, "lease expiry or whole-frame drop count incorrect");
        ready = 1;
        check_beat(64'h20000018000000c0, 0);
        check_beat(64'hfedcba9801234567, 0);
        check_beat(64'h0000000074736574, 1);
        if (valid)
            $fatal(1, "extra packet after expiry");

        renew = 1;
        event_valid = 1;
        @(negedge clk);
        renew = 0;
        stop = 1;
        check_beat(64'h20030018000000c0, 0);
        check_beat(64'hfedcba9801234567, 0);
        check_beat(64'h00000003deadbeef, 1);
        if (active || valid || dropped != 2)
            $fatal(1, "stop admitted another event");
        reset = 1;
        @(negedge clk);
        if (active || valid || dropped != 0)
            $fatal(1, "reset failed");
        $display("C0 extension probe passed");
        $finish;
    end

    initial begin
        #3000;
        $fatal(1, "timeout");
    end
endmodule
