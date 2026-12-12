// Translate complex ADC codes without discarding the mixer's fractional bits.
module b210_narrowband_mixer #(
  parameter NCO_MEM = "narrowband_sine.mem"
)(
  input wire clk,
  input wire reset,
  input wire in_valid,
  input wire signed [11:0] sample_i,
  input wire signed [11:0] sample_q,
  input wire [63:0] sample_tick,
  input wire load_phase,
  input wire [31:0] phase_seed,
  input wire [31:0] phase_step,
  output reg out_valid,
  output reg signed [31:0] mixed_i,
  output reg signed [31:0] mixed_q,
  output reg [63:0] mixed_tick
);
  reg [31:0] phase;
  wire [31:0] current_phase = load_phase ? phase_seed : phase;
  wire [11:0] sin_index = current_phase[31:20];
  wire [11:0] cos_index = sin_index + 12'd1024;

  function [9:0] quarter_address(input [11:0] index);
    begin
      quarter_address = index[10] ? -index[9:0] : index[9:0];
    end
  endfunction

  reg [17:0] sine [0:1023];
  initial $readmemh(NCO_MEM, sine);
  reg [17:0] sin_word, cos_word;
  reg sin_rail, cos_rail, sin_negative, cos_negative;
  reg valid_rom, valid_product;
  reg signed [11:0] i_rom, q_rom;
  reg [63:0] tick_rom, tick_product;
  wire signed [18:0] sin_mag = sin_rail ? 19'sd131072 : $signed({1'b0, sin_word});
  wire signed [18:0] cos_mag = cos_rail ? 19'sd131072 : $signed({1'b0, cos_word});
  wire signed [18:0] s = sin_negative ? -sin_mag : sin_mag;
  wire signed [18:0] c = cos_negative ? -cos_mag : cos_mag;
  reg signed [30:0] ic, qs, qc, is_product;

  always @(posedge clk) begin
    if (reset) begin
      phase <= 0;
      valid_rom <= 0;
      valid_product <= 0;
      out_valid <= 0;
    end else begin
      phase <= current_phase + phase_step;
      valid_rom <= in_valid;
      valid_product <= valid_rom;
      out_valid <= valid_product;
    end

    sin_word <= sine[quarter_address(sin_index)];
    cos_word <= sine[quarter_address(cos_index)];
    sin_rail <= sin_index[10:0] == 11'd1024;
    cos_rail <= cos_index[10:0] == 11'd1024;
    sin_negative <= sin_index[11];
    cos_negative <= cos_index[11];
    i_rom <= sample_i;
    q_rom <= sample_q;
    tick_rom <= sample_tick;

    ic <= i_rom * c;
    qs <= q_rom * s;
    qc <= q_rom * c;
    is_product <= i_rom * s;
    tick_product <= tick_rom;

    mixed_i <= ic + qs;
    mixed_q <= qc - is_product;
    mixed_tick <= tick_product;
  end
endmodule
