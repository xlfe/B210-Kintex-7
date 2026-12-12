`timescale 1ns/1ps

module b210_rx_pattern_chains_tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg rst = 1, run = 0, set_stb = 0, configure = 0;
  reg [7:0] set_addr = 0;
  reg [31:0] set_data = 0, command = 0, adc = 0, expected = 0;
  wire [31:0] injected, sample;
  reg use_injector = 0;
  reg rx_cic_round = 0;
  reg rx_cordic_round = 0;
  reg rx_prescale_round = 0;
  reg rx_output_round = 0;
  integer cic_rate = 1;
  wire [31:0] input_word = use_injector ? injected : expected;
  wire strobe;
  reg [32:0] reference [0:511];

  b210_rx_pattern injector (.clk(clk), .rst(rst), .configure(configure),
    .command(command), .samples_in(adc), .samples_out(injected), .mode());
  vendor_chains_dut ddc (.clk(clk), .rst(rst), .run(run),
    .wideband_enable(1'b0), .wideband_active(),
    .cic_compensation_enable(1'b0), .cic_compensation_active(),
    .set_stb(set_stb), .set_addr(set_addr), .set_data(set_data),
    .rx_i({input_word[31:16], 8'b0}), .rx_q({input_word[15:0], 8'b0}),
    .rx_cic_round(rx_cic_round), .rx_cordic_round(rx_cordic_round), .rx_prescale_round(rx_prescale_round), .rx_output_round(rx_output_round), .rx_sample(sample), .rx_strobe(strobe), .tx_sample(32'd0), .tx_cic_round(1'b0),
    .tx_i(), .tx_q(), .tx_strobe());

  task write_setting(input [7:0] address, input [31:0] value);
    @(negedge clk);
    set_stb = 1;
    set_addr = address;
    set_data = value;
    @(negedge clk);
    set_stb = 0;
  endtask

  task compare_pattern(input integer selection, input bit compare);
    integer cycle, output_count, nonzero, first_nonzero, last_strobe;
    reg [31:0] reversed_lfsr;
    reg [31:0] word;
    @(negedge clk);
    rst = 1;
    use_injector = compare;
    run = 0;
    adc = 0;
    expected = 0;
    repeat (8) @(negedge clk);
    rst = 0;
    write_setting(0, 0);
    write_setting(1, 65536);
    write_setting(2, cic_rate);
    @(negedge clk);
    run = 1;
    repeat (256) @(negedge clk);
    command = selection;
    configure = 1;
    @(negedge clk);
    configure = 0;
    output_count = 0;
    last_strobe = -1;
    nonzero = 0;
    first_nonzero = -1;
    reversed_lfsr = 32'h80000000;
    for (cycle = 0; cycle < 512; cycle = cycle + 1) begin
      adc = 32'h00100020 + (cycle << 16);
      case (selection)
        0: expected = adc;
        1: expected = {16'sd16384, -16'sd8192};
        2: expected = cycle == 0 ? 32'h40000000 : 0;
        3: case (cycle % 4)
             0: expected = {16'sd16384, 16'sd0};
             1: expected = {16'sd0, 16'sd16384};
             2: expected = {-16'sd16384, 16'sd0};
             3: expected = {16'sd0, -16'sd16384};
           endcase
        4: begin
          for (integer bit_no = 0; bit_no < 32; bit_no = bit_no + 1)
            word[bit_no] = reversed_lfsr[31-bit_no];
          expected = (word >> 20 << 16) | ((word >> 4) & 4095);
          reversed_lfsr = {^(reversed_lfsr & 32'hc0000401), reversed_lfsr[31:1]};
        end
      endcase
      @(posedge clk);
      #1;
      if (^strobe === 1'bx || (strobe && ^sample === 1'bx))
        $fatal(1, "Unknown DDC output in mode %0d", selection);
      if (!compare)
        reference[cycle] = {strobe, sample};
      else if (strobe !== reference[cycle][32] ||
               (strobe && sample !== reference[cycle][31:0]))
        $fatal(1, "DDC mismatch in mode %0d at sample %0d", selection, cycle);
      if (strobe) begin
        if (last_strobe != -1 && cycle - last_strobe != cic_rate)
          $fatal(1, "Wrong strobe cadence at rate %0d", cic_rate);
        last_strobe = cycle;
        output_count = output_count + 1;
        if (sample != 0) begin
          nonzero = nonzero + 1;
          if (first_nonzero < 0) first_nonzero = cycle;
        end
      end
      @(negedge clk);
    end
    if (output_count < 512 / cic_rate || output_count > (512 + cic_rate - 1) / cic_rate || nonzero == 0)
      $fatal(1, "Insufficient output in mode %0d", selection);
    if (cic_rate == 1 && selection == 2 && (nonzero != 1 || first_nonzero != 38))
      $fatal(1, "Unexpected impulse response at R1 with halfbands bypassed");
    if (compare) $display("RX_PATTERN_DDC rate=%0d cic_rne=%0d cordic_rne=%0d prescale_rne=%0d output_rne=%0d mode=%0d outputs=%0d nonzero=%0d first_nonzero_clock=%0d",
             cic_rate, rx_cic_round, rx_cordic_round, rx_prescale_round, rx_output_round, selection, output_count, nonzero, first_nonzero);
  endtask

  initial begin
    rx_cic_round = $test$plusargs("rx_cic_rne");
    rx_cordic_round = $test$plusargs("rx_cordic_rne");
    rx_prescale_round = $test$plusargs("rx_prescale_rne");
    rx_output_round = $test$plusargs("rx_output_rne");
    if ($test$plusargs("rx_cic_rate_7"))
      cic_rate = 7;
    for (integer mode = 0; mode <= 4; mode = mode + 1) begin
      compare_pattern(mode, 0);
      compare_pattern(mode, 1);
    end
    $display("RX_PATTERN_DDC_PASS");
    $finish;
  end
endmodule
