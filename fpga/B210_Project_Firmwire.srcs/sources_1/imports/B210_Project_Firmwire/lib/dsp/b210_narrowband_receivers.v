// Receive-only channels. Configuration strobes and samples are in the
// same radio clock domain. Only the reconfigured channel drops a sample.
module b210_narrowband_receivers #(
  parameter CHANNELS = 8
)(
  input wire clk,
  input wire reset,
  input wire in_valid,
  input wire signed [11:0] sample_i,
  input wire signed [11:0] sample_q,
  input wire [63:0] sample_tick,
  input wire [CHANNELS-1:0] configure,
  input wire [CHANNELS-1:0] enable,
  input wire [2*CHANNELS-1:0] rate_select,
  input wire [32*CHANNELS-1:0] phase_step,
  input wire [32*CHANNELS-1:0] phase_seed,
  input wire [32*CHANNELS-1:0] epoch,
  output wire [CHANNELS-1:0] out_valid,
  output wire [64*CHANNELS-1:0] out_tick,
  output wire [32*CHANNELS-1:0] out_epoch,
  output wire [16*CHANNELS-1:0] out_i,
  output wire [16*CHANNELS-1:0] out_q
);
  genvar channel;
  generate
    for (channel = 0; channel < CHANNELS; channel = channel + 1) begin : receiver
      reg enabled, load;
      reg [1:0] rate;
      reg [31:0] step, seed, label;
      wire clear = reset || configure[channel];
      wire accepting = enabled && in_valid;
      wire mixed_valid;
      wire signed [31:0] mixed_i, mixed_q;
      wire [63:0] mixed_tick;

      always @(posedge clk) begin
        if (reset) begin
          enabled <= 0;
          load <= 0;
          rate <= 0;
          step <= 0;
          seed <= 0;
          label <= 0;
        end else if (configure[channel]) begin
          enabled <= enable[channel] && rate_select[2*channel+:2] != 3;
          load <= 1;
          rate <= rate_select[2*channel+:2];
          step <= phase_step[32*channel+:32];
          seed <= phase_seed[32*channel+:32];
          label <= epoch[32*channel+:32];
        end else if (accepting)
          load <= 0;
      end

      b210_narrowband_mixer mixer (
        .clk(clk), .reset(clear), .in_valid(accepting),
        .sample_i(sample_i), .sample_q(sample_q), .sample_tick(sample_tick),
        .load_phase(load && accepting), .phase_seed(seed), .phase_step(step),
        .out_valid(mixed_valid), .mixed_i(mixed_i), .mixed_q(mixed_q), .mixed_tick(mixed_tick)
      );

      b210_narrowband_history history (
        .clk(clk), .reset(reset), .restart(configure[channel]), .in_valid(mixed_valid),
        .rate_select(rate), .mixed_i(mixed_i), .mixed_q(mixed_q), .mixed_tick(mixed_tick),
        .out_valid(out_valid[channel]), .out_tick(out_tick[64*channel+:64]),
        .out_i(out_i[16*channel+:16]), .out_q(out_q[16*channel+:16])
      );

      assign out_epoch[32*channel+:32] = label;
    end
  endgenerate
endmodule
