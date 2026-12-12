`timescale 1ns/1ps

module candidate_fir_tb #(parameter TAPS = 33);
  localparam FRACTION = 15;
  reg clk = 0;
  reg reset, valid;
  reg signed [15:0] sample;
  reg signed [17:0] coefficient [0:TAPS-1];
  reg signed [15:0] history [0:TAPS-2];
  reg signed [47:0] sum, registered_sum;
  reg signed [15:0] direct_output, retimed_output;
  reg direct_valid = 0, sum_valid = 0, retimed_valid = 0;
  integer tap;

  always @* begin
    sum = sample * coefficient[0];
    for (integer k = 1; k < TAPS; k = k + 1)
      sum = sum + history[k-1] * coefficient[k];
  end

  function automatic signed [15:0] narrow(input signed [47:0] value);
    reg signed [47:0] rounded;
    reg [FRACTION-1:0] remainder;
    begin
      rounded = value >>> FRACTION;
      remainder = value[FRACTION-1:0];
      if (remainder > 16384 || (remainder == 16384 && rounded[0]))
        rounded = rounded + 1;
      if (rounded > 32767)
        narrow = 32767;
      else if (rounded < -32768)
        narrow = -32768;
      else
        narrow = rounded[15:0];
    end
  endfunction

  always @(posedge clk) begin
    if (reset) begin
      for (tap = 0; tap < TAPS-1; tap = tap + 1)
        history[tap] <= 0;
      direct_valid <= 0;
      sum_valid <= 0;
      retimed_valid <= 0;
    end else begin
      direct_valid <= valid;
      sum_valid <= valid;
      retimed_valid <= sum_valid;
      if (valid) begin
        for (tap = TAPS-2; tap > 0; tap = tap - 1)
          history[tap] <= history[tap-1];
        history[0] <= sample;
        direct_output <= narrow(sum);
        registered_sum <= sum;
      end
      if (sum_valid)
        retimed_output <= narrow(registered_sum);
    end
  end

  integer file, fields, cycle = 0;
  reg expected_valid, expected_delayed_valid;
  reg signed [15:0] expected, expected_delayed;
  initial begin
    $readmemh("taps.hex", coefficient);
    file = $fopen("stimulus.txt", "r");
    if (!file) $fatal(1, "Could not open stimulus.txt");
    while (!$feof(file)) begin
      fields = $fscanf(file, "%d %d %h %d %h %d %h\n", reset, valid, sample,
          expected_valid, expected, expected_delayed_valid, expected_delayed);
      if (fields != 7) $fatal(1, "Invalid vector at cycle %0d", cycle);
      #1 clk = 1;
      #1;
      if (direct_valid !== expected_valid ||
          (direct_valid && direct_output !== expected))
        $fatal(1, "Direct arithmetic mismatch at cycle %0d", cycle);
      if (retimed_valid !== expected_delayed_valid ||
          (retimed_valid && retimed_output !== expected_delayed))
        $fatal(1, "Retimed arithmetic or valid mismatch at cycle %0d", cycle);
      clk = 0;
      cycle = cycle + 1;
    end
    if (cycle != 1502) $fatal(1, "Unexpected vector count: %0d", cycle);
    $finish;
  end
endmodule
