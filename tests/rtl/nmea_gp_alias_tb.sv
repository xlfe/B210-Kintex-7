module nmea_gp_alias_tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg rst = 1, in_valid = 0;
  reg [7:0] in_byte;
  wire in_ready, out_empty;
  wire [7:0] out_byte;
  reg [7:0] stimulus [0:2047];
  integer count, cycle = 0;
  wire out_ready = cycle % 5 == 0;

  nmea_gp_alias dut (.*);
  always @(posedge clk) begin
    cycle <= cycle + 1;
    if (!rst && !out_empty && out_ready)
      $display("UART_BYTE %02x", out_byte);
  end

  initial begin
    if (!$value$plusargs("count=%d", count)) $fatal(1, "Missing byte count");
    $readmemh("input.hex", stimulus, 0, count - 1);
    repeat (4) @(negedge clk);
    rst = 0;
    for (integer i = 0; i < count; i = i + 1) begin
      in_valid = 1;
      in_byte = stimulus[i];
      @(posedge clk);
      while (!in_ready) @(posedge clk);
      @(negedge clk);
    end
    in_valid = 0;
    repeat (800) @(negedge clk);
    $finish;
  end
endmodule
