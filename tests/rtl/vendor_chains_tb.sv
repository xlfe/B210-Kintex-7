`timescale 1ns/1ps

module vendor_chains_tb;
  reg clk = 0;
  always #5 clk = ~clk;

  reg rst = 1, run = 0, set_stb = 0;
  reg [7:0] set_addr = 0;
  reg [31:0] set_data = 0;
  reg [23:0] rx_i = 0, rx_q = 0;
  reg [31:0] tx_sample = {16'd4096, 16'd2048};
  wire [31:0] rx_sample;
  wire [23:0] tx_i, tx_q;
  wire rx_strobe, tx_strobe;

  vendor_chains_dut dut (.*);

  task write_setting(input [7:0] addr, input [31:0] value);
    begin
      @(negedge clk);
      set_stb = 1;
      set_addr = addr;
      set_data = value;
      @(negedge clk);
      set_stb = 0;
    end
  endtask

  reg [47:0] tone [0:63];
  integer trace;
  task capture(input integer rate, input integer halfbands);
    integer cycle, rate_word, warmup;
    begin
      @(negedge clk);
      run = 0;
      rst = 1;
      repeat (8) @(negedge clk);
      rst = 0;
      rate_word = rate | (halfbands == 0 ? 0 : halfbands == 1 ? 512 : 768);
      write_setting(0, -32'sd67108864); // RX mixer: -Fs/64.
      write_setting(1, 65536);
      write_setting(2, rate_word);
      write_setting(8, 32'd67108864);  // TX mixer: +Fs/64.
      write_setting(9, 512);
      write_setting(10, rate_word);
      warmup = 64 * rate * (1 << halfbands);
      @(negedge clk);
      run = 1;
      for (cycle = 0; cycle < warmup + 1024; cycle = cycle + 1) begin
        {rx_i, rx_q} = tone[cycle % 64];
        @(posedge clk);
        #1;
        if (cycle >= warmup) begin
          if ((rx_strobe !== 0 && rx_strobe !== 1) ||
              (tx_strobe !== 0 && tx_strobe !== 1) ||
              (^tx_i === 1'bx) || (^tx_q === 1'bx) ||
              (rx_strobe && (^rx_sample === 1'bx)))
            $fatal(1, "Unknown chain output at rate=%0d hb=%0d cycle=%0d", rate, halfbands, cycle);
          $fdisplay(trace, "%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d",
              rate, halfbands, cycle, rx_strobe,
              $signed(rx_sample[31:16]), $signed(rx_sample[15:0]),
              tx_strobe, $signed(tx_i), $signed(tx_q));
        end
        @(negedge clk);
      end
      run = 0;
      repeat (128) @(negedge clk);
      if (rx_strobe !== 0 || tx_strobe !== 0)
        $fatal(1, "Chain strobe did not stop when run was withdrawn");
    end
  endtask

  initial begin
    $readmemh("tone.hex", tone);
    trace = $fopen("trace.csv", "w");
    if (!trace) $fatal(1, "Could not open trace.csv");
    $fdisplay(trace, "rate,halfbands,cycle,rx_strobe,rx_i,rx_q,tx_strobe,tx_i,tx_q");
    capture(1, 0);
    capture(7, 0);
    capture(1, 1);
    capture(7, 1);
    capture(1, 2);
    capture(7, 2);
    $fclose(trace);
    $display("VENDOR_CHAINS_PASS");
    $finish;
  end
endmodule
