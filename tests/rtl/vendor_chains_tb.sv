`timescale 1ns/1ps

module vendor_chains_tb;
  reg clk = 0;
  always #5 clk = ~clk;

  reg rst = 1, run = 0, set_stb = 0;
  reg [7:0] set_addr = 0;
  reg [31:0] set_data = 0;
  reg [23:0] rx_i = 0, rx_q = 0;
  reg [31:0] tx_sample = {16'd4096, 16'd2048};
  reg rx_cic_round = 0, tx_cic_round = 0, rx_cordic_round = 0, rx_prescale_round = 0, rx_output_round = 0;
  wire [31:0] rx_sample;
  wire [23:0] tx_i, tx_q;
  wire rx_strobe, tx_strobe, cic_compensation_active;
  reg cic_compensation_enable = 0, wideband_enable = 0;
  wire wideband_active;

  localparam [15:0] IDLE_I = 16'h55aa, IDLE_Q = 16'haa55;
  wire [15:0] dac_vendor_i, dac_vendor_q, dac_rne_i, dac_rne_q;
  vendor_chains_dut dut (.*);

  function automatic [15:0] expected_rne(input [23:0] sample);
    integer code, residue;
    begin
      code = $signed(sample);
      residue = code % 4096;
      code = code / 4096;
      if (residue > 2048 || (residue == 2048 && code % 2 != 0))
        code = code + 1;
      if (residue < -2048 || (residue == -2048 && code % 2 != 0))
        code = code - 1;
      if (code > 2047)
        code = 2047;
      expected_rne = code * 16;
    end
  endfunction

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
    integer cycle, rate_word, warmup, changed_words;
    reg [23:0] before_i, before_q;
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
      if (cic_compensation_active !== (cic_compensation_enable && rate != 1))
        $fatal(1, "Unexpected compensation state at rate=%0d hb=%0d", rate, halfbands);
      if (wideband_active !== (wideband_enable && rate == 1 && halfbands == 0))
        $fatal(1, "Unexpected wideband state at rate=%0d hb=%0d", rate, halfbands);
      run = 1;
      changed_words = 0;
      for (cycle = 0; cycle < warmup + 1024; cycle = cycle + 1) begin
        {rx_i, rx_q} = tone[cycle % 64];
        @(posedge clk);
        before_i = tx_i;
        before_q = tx_q;
        #1;
        if (cycle >= warmup) begin
          if ((rx_strobe !== 0 && rx_strobe !== 1) ||
              (tx_strobe !== 0 && tx_strobe !== 1) ||
              (^tx_i === 1'bx) || (^tx_q === 1'bx) ||
              (rx_strobe && (^rx_sample === 1'bx)))
            $fatal(1, "Unknown chain output at rate=%0d hb=%0d cycle=%0d", rate, halfbands, cycle);
          if ({dac_vendor_i, dac_vendor_q} !== {before_i[23:8], before_q[23:8]} ||
              dac_rne_i !== expected_rne(before_i) || dac_rne_q !== expected_rne(before_q))
            $fatal(1, "DAC mode or cycle mismatch at rate=%0d hb=%0d cycle=%0d", rate, halfbands, cycle);
          if ({dac_vendor_i[15:4], dac_vendor_q[15:4]} != {dac_rne_i[15:4], dac_rne_q[15:4]})
            changed_words = changed_words + 1;
          $fdisplay(trace, "%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d",
              rate, halfbands, cycle, rx_strobe,
              $signed(rx_sample[31:16]), $signed(rx_sample[15:0]),
              tx_strobe, $signed(tx_i), $signed(tx_q));
        end
        @(negedge clk);
      end
      run = 0;
      @(negedge clk);
      if ({dac_vendor_i, dac_vendor_q, dac_rne_i, dac_rne_q} !== {IDLE_I, IDLE_Q, IDLE_I, IDLE_Q})
        $fatal(1, "DAC idle word changed");
      $display("TX_DAC_CASE_PASS rate=%0d hb=%0d changed_words=%0d", rate, halfbands, changed_words);
      repeat (127) @(negedge clk);
      if (rx_strobe !== 0 || tx_strobe !== 0)
        $fatal(1, "Chain strobe did not stop when run was withdrawn");
    end
  endtask

  initial begin
    $readmemh("tone.hex", tone);
    rx_cic_round = $test$plusargs("rx_cic_rne");
    tx_cic_round = $test$plusargs("tx_cic_rne");
    rx_cordic_round = $test$plusargs("rx_cordic_rne");
    rx_prescale_round = $test$plusargs("rx_prescale_rne");
    rx_output_round = $test$plusargs("rx_output_rne");
    cic_compensation_enable = $test$plusargs("cic_compensation");
    wideband_enable = $test$plusargs("wideband_rx");
    trace = $fopen(wideband_enable ? "trace-wideband.csv" :
                   cic_compensation_enable ? "trace-cic-compensation.csv" :
                   rx_output_round ? "trace-rx-output-rne.csv" :
                   rx_prescale_round ? "trace-rx-prescale-rne.csv" :
                   rx_cordic_round ? "trace-rx-cordic-rne.csv" :
                   tx_cic_round ? "trace-tx-rne.csv" :
                   rx_cic_round ? "trace-rne.csv" : "trace.csv", "w");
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
