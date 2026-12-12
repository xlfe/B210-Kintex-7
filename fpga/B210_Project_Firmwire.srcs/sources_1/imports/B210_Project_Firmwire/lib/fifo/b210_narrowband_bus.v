// Arbitrate complete C2c packets. With the lease closed, finish a
// packet already in progress and drain queued blocks without forwarding.
module b210_narrowband_bus (
  input wire clk,
  input wire reset,
  input wire enabled,
  input wire [7:0] block_valid, block_barrier,
  output wire [7:0] barriers_drained,
  output wire [7:0] block_ready,
  input wire [255:0] block_sequence, block_epoch, block_dropped,
  input wire [511:0] block_tick,
  input wire [63:0] block_decimation,
  input wire [7:0] iq_valid,
  output wire [7:0] iq_ready,
  input wire [511:0] iq_pair,
  output wire busy,
  output wire [63:0] out_data,
  output wire out_valid, out_last,
  input wire out_ready
);
  reg [2:0] preferred, selected, pick;
  reg sending, discarding;
  reg [6:0] discard_count;
  reg [31:0] wire_sequence;
  integer offset;
  reg [2:0] candidate;
  always @* begin
    pick = preferred;
    for (offset = 7; offset >= 0; offset = offset - 1) begin
      candidate = preferred + offset[2:0];
      if (block_valid[candidate])
        pick = candidate;
    end
  end

  wire packet_ready, packet_iq_ready;
  wire available = block_valid[pick];
  wire marker = block_barrier[pick];
  wire idle = !reset && !sending && !discarding;
  wire take_marker = idle && available && marker;
  wire discard_start = idle && !enabled && available && !marker;
  wire start_packet = available && !marker && packet_ready;
  wire take = start_packet || take_marker || discard_start;
  assign barriers_drained = take_marker ? 8'b1 << pick : 8'b0;
  assign block_ready = take ? 8'b1 << pick : 8'b0;
  assign iq_ready = (!reset && (discarding || packet_iq_ready)) ? 8'b1 << selected : 8'b0;
  assign busy = !reset && (sending || discarding || (|block_valid));

  b210_narrowband_packetiser packet (
    .clk(clk), .reset(reset), .enabled(enabled && !discarding),
    .block_valid(available && !marker), .block_ready(packet_ready),
    .wire_sequence(wire_sequence), .stream_sequence(block_sequence[32*pick+:32]),
    .epoch(block_epoch[32*pick+:32]), .receiver(pick), .radio(1'b0),
    .decimation(block_decimation[8*pick+:8]), .dropped_samples(block_dropped[32*pick+:32]),
    .first_tick(block_tick[64*pick+:64]), .iq_valid(iq_valid[selected]),
    .iq_ready(packet_iq_ready), .iq_pair(iq_pair[64*selected+:64]),
    .out_valid(out_valid), .out_ready(out_ready), .out_last(out_last), .out_data(out_data)
  );

  always @(posedge clk) begin
    if (reset) begin
      preferred <= 0;
      selected <= 0;
      sending <= 0;
      discarding <= 0;
      discard_count <= 0;
      wire_sequence <= 0;
    end else begin
      if (take) begin
        preferred <= pick + 1'b1;
        selected <= pick;
        sending <= start_packet;
        discarding <= discard_start;
        discard_count <= 0;
      end
      if (discarding && iq_valid[selected]) begin
        discard_count <= discard_count + 1'b1;
        if (&discard_count)
          discarding <= 0;
      end
      if (out_valid && out_ready && out_last) begin
        wire_sequence <= wire_sequence + 1'b1;
        sending <= 0;
      end
    end
  end
endmodule
