// SPDX-License-Identifier: LGPL-3.0-or-later
// Passive monitor of the signed 12-bit converter codes in the radio domain.
module b210_adc_monitor #(
    parameter COUNTER_WIDTH = 32
) (
    input wire clk, rst,
    input wire [11:0] sample_i, sample_q,
    input wire configure,
    input wire [31:0] command,
    output wire [63:0] status,
    output reg [63:0] clips = 0,
    output reg [63:0] peaks = 0
);
    reg enabled = 0, snapshot_valid = 0;
    reg [31:0] generation = 0;
    reg [4:0] snapshot_flags = 0;
    reg [COUNTER_WIDTH-1:0] count = 0, clip_i_count = 0, clip_q_count = 0;
    reg [11:0] peak_i = 0, peak_q = 0;
    reg clip_i_seen = 0, clip_q_seen = 0;
    wire [11:0] mag_i = sample_i[11] ? -sample_i : sample_i;
    wire [11:0] mag_q = sample_q[11] ? -sample_q : sample_q;
    wire clip_i = sample_i == 12'h800 || sample_i == 12'h7ff;
    wire clip_q = sample_q == 12'h800 || sample_q == 12'h7ff;
    wire [31:0] wide_count = {{(32-COUNTER_WIDTH){1'b0}}, count};
    wire [31:0] wide_clip_i = {{(32-COUNTER_WIDTH){1'b0}}, clip_i_count};
    wire [31:0] wide_clip_q = {{(32-COUNTER_WIDTH){1'b0}}, clip_q_count};

    assign status = {generation, 25'd0, snapshot_flags, snapshot_valid, enabled};
    wire clear = configure && command == 2;
    wire stopping = configure && command == 0;

    always @(posedge clk) begin
      if (rst) begin
        enabled <= 0;
        generation <= 0;
        snapshot_valid <= 0;
        snapshot_flags <= 0;
        clips <= 0;
        peaks <= 0;
      end else if (configure) begin
        case (command)
          0: enabled <= 0;
          1: enabled <= 1;
          2: snapshot_valid <= 0;
          3: begin
            generation <= generation + 1'b1;
            snapshot_valid <= 1;
            snapshot_flags <= {&count, &clip_q_count, &clip_i_count, clip_q_seen, clip_i_seen};
            clips <= {wide_clip_q, wide_clip_i};
            peaks <= {wide_count, 8'd0, peak_q, peak_i};
          end
        endcase
      end
    end

    always @(posedge clk) begin
      if (rst || clear) begin
        count <= 0;
        clip_i_count <= 0;
        clip_q_count <= 0;
        peak_i <= 0;
        peak_q <= 0;
        clip_i_seen <= 0;
        clip_q_seen <= 0;
      end else if (enabled && !stopping) begin
        if (!(&count)) count <= count + 1'b1;
        if (mag_i > peak_i) peak_i <= mag_i;
        if (mag_q > peak_q) peak_q <= mag_q;
        if (clip_i) begin
          clip_i_seen <= 1;
          if (!(&clip_i_count)) clip_i_count <= clip_i_count + 1'b1;
        end
        if (clip_q) begin
          clip_q_seen <= 1;
          if (!(&clip_q_count)) clip_q_count <= clip_q_count + 1'b1;
        end
      end
    end
endmodule
