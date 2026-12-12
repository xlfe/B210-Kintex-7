// Eight symmetric tap pairs per cycle plus the centre tap once per output.
// Upstream supplies one complete set of products for each decimated output.
module b210_narrowband_fir_mac (
  input wire clk,
  input wire reset,
  input wire in_valid,
  input wire first,
  input wire last,
  input wire [63:0] aperture_tick,
  input wire [8*32-1:0] first_i,
  input wire [8*32-1:0] first_q,
  input wire [8*32-1:0] second_i,
  input wire [8*32-1:0] second_q,
  input wire [8*23-1:0] coefficients,
  input wire signed [31:0] centre_i,
  input wire signed [31:0] centre_q,
  input wire signed [22:0] centre_coefficient,
  output reg out_valid,
  output reg [63:0] out_tick,
  output reg signed [15:0] out_i,
  output reg signed [15:0] out_q
);
  reg signed [55:0] product_i [0:7];
  reg signed [55:0] product_q [0:7];
  reg signed [63:0] sum4_i [0:3];
  reg signed [63:0] sum4_q [0:3];
  reg signed [63:0] sum2_i [0:1];
  reg signed [63:0] sum2_q [0:1];
  reg signed [63:0] centre_pipe_i [0:2];
  reg signed [63:0] centre_pipe_q [0:2];
  reg signed [63:0] sum_i, sum_q;
  reg signed [63:0] acc_i, acc_q;
  reg [3:0] valid_pipe, first_pipe, last_pipe;
  reg [63:0] tick_pipe [0:3];

  genvar lane;
  generate
    for (lane = 0; lane < 8; lane = lane + 1) begin : products
      wire signed [32:0] pair_i = $signed(first_i[lane*32+:32]) + $signed(second_i[lane*32+:32]);
      wire signed [32:0] pair_q = $signed(first_q[lane*32+:32]) + $signed(second_q[lane*32+:32]);
      wire signed [22:0] coefficient = coefficients[lane*23+:23];
      always @(posedge clk) begin
        product_i[lane] <= pair_i * coefficient;
        product_q[lane] <= pair_q * coefficient;
      end
    end
    for (lane = 0; lane < 4; lane = lane + 1) begin : reduce4
      always @(posedge clk) begin
        sum4_i[lane] <= product_i[2*lane] + product_i[2*lane+1];
        sum4_q[lane] <= product_q[2*lane] + product_q[2*lane+1];
      end
    end
    for (lane = 0; lane < 2; lane = lane + 1) begin : reduce2
      always @(posedge clk) begin
        sum2_i[lane] <= sum4_i[2*lane] + sum4_i[2*lane+1];
        sum2_q[lane] <= sum4_q[2*lane] + sum4_q[2*lane+1];
      end
    end
  endgenerate

  function [15:0] round_clip(input signed [63:0] value);
    reg signed [63:0] rounded;
    reg [38:0] fraction;
    begin
      // Remove 17 mixer and 22 filter fractional bits.
      rounded = value >>> 39;
      fraction = value[38:0];
      if (fraction > 39'h4000000000 || (fraction == 39'h4000000000 && rounded[0]))
        rounded = rounded + 1;
      if (rounded > 32767)
        round_clip = 16'h7fff;
      else if (rounded < -32768)
        round_clip = 16'h8000;
      else
        round_clip = rounded[15:0];
    end
  endfunction

  wire signed [63:0] next_i = first_pipe[3] ? sum_i : acc_i + sum_i;
  wire signed [63:0] next_q = first_pipe[3] ? sum_q : acc_q + sum_q;
  always @(posedge clk) begin
    centre_pipe_i[0] <= centre_i * centre_coefficient;
    centre_pipe_q[0] <= centre_q * centre_coefficient;
    centre_pipe_i[1] <= centre_pipe_i[0];
    centre_pipe_q[1] <= centre_pipe_q[0];
    centre_pipe_i[2] <= centre_pipe_i[1];
    centre_pipe_q[2] <= centre_pipe_q[1];
    sum_i <= sum2_i[0] + sum2_i[1] + centre_pipe_i[2];
    sum_q <= sum2_q[0] + sum2_q[1] + centre_pipe_q[2];
    tick_pipe[0] <= aperture_tick;
    tick_pipe[1] <= tick_pipe[0];
    tick_pipe[2] <= tick_pipe[1];
    tick_pipe[3] <= tick_pipe[2];
    if (reset) begin
      valid_pipe <= 0;
      first_pipe <= 0;
      last_pipe <= 0;
      out_valid <= 0;
      acc_i <= 0;
      acc_q <= 0;
    end else begin
      valid_pipe <= {valid_pipe[2:0], in_valid};
      first_pipe <= {first_pipe[2:0], first};
      last_pipe <= {last_pipe[2:0], last};
      out_valid <= valid_pipe[3] && last_pipe[3];
      if (valid_pipe[3]) begin
        acc_i <= next_i;
        acc_q <= next_q;
        if (last_pipe[3]) begin
          out_i <= round_clip(next_i);
          out_q <= round_clip(next_q);
          out_tick <= tick_pipe[3];
        end
      end
    end
  end
endmodule
