// Serialize one reserved block of 256 SC16 samples into a C0 CHDR packet.
module b210_narrowband_packetiser (
  input wire clk,
  input wire reset,
  input wire enabled,
  input wire block_valid,
  output wire block_ready,
  input wire [31:0] wire_sequence,
  input wire [31:0] stream_sequence,
  input wire [31:0] epoch,
  input wire [2:0] receiver,
  input wire radio,
  input wire [7:0] decimation,
  input wire [31:0] dropped_samples,
  input wire [63:0] first_tick,
  input wire iq_valid,
  output wire iq_ready,
  input wire [63:0] iq_pair,
  output wire out_valid,
  input wire out_ready,
  output wire out_last,
  output reg [63:0] out_data
);
  localparam [15:0] PACKET_BYTES = 16'd1072;
  localparam [31:0] MAGIC = 32'h424e3243;
  localparam [7:0] LAST = 8'd133;

  reg active;
  reg [7:0] beat;
  reg [31:0] packet_id, sequence_latched, epoch_latched, dropped_latched;
  reg [63:0] tick;
  reg [2:0] receiver_latched;
  reg radio_latched;
  reg [7:0] decimation_latched;

  wire header = beat < 6;
  assign block_ready = !reset && enabled && !active;
  assign out_valid = !reset && active && (header || iq_valid);
  assign out_last = active && beat == LAST;
  assign iq_ready = !reset && active && !header && out_ready;

  always @* begin
    case (beat)
      0: out_data = {4'h2, packet_id[11:0], PACKET_BYTES, 32'h000000c0};
      1: out_data = tick;
      2: out_data = {packet_id, MAGIC};
      3: out_data = {sequence_latched, epoch_latched};
      4: out_data = {8'd0, decimation_latched, 7'd0, radio_latched,
                     5'd0, receiver_latched, dropped_latched};
      5: out_data = {32'd56000000, 16'd0, 16'd256};
      default: out_data = iq_pair;
    endcase
  end

  always @(posedge clk) begin
    if (reset) begin
      active <= 0;
      beat <= 0;
    end else if (block_ready && block_valid) begin
      active <= 1;
      beat <= 0;
      packet_id <= wire_sequence;
      sequence_latched <= stream_sequence;
      epoch_latched <= epoch;
      receiver_latched <= receiver;
      radio_latched <= radio;
      decimation_latched <= decimation;
      dropped_latched <= dropped_samples;
      tick <= first_tick;
    end else if (out_valid && out_ready) begin
      if (out_last)
        active <= 0;
      else
        beat <= beat + 1;
    end
  end
endmodule
