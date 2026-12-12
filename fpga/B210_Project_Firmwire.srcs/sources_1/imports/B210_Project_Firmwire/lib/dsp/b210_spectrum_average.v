// SPDX-License-Identifier: LGPL-3.0-or-later
// One power bin per cycle. A complete report is emitted without
// backpressure; the transport boundary must admit or drop whole reports.
module b210_spectrum_average #(
    parameter LOG_N = 10,
    parameter AVERAGE_LOG2 = 9
) (
    input wire clk, reset, in_valid,
    input wire [LOG_N-1:0] in_bin,
    input wire [37:0] in_power,
    input wire [97:0] in_meta,
    output reg out_valid,
    output reg [LOG_N-1:0] out_bin,
    output reg [37:0] out_mean, out_peak,
    output reg [97:0] out_meta
);
    localparam N = 1 << LOG_N;
    localparam [63:0] TICK_STRIDE = 64'd1 << LOG_N;
    localparam SUM_WIDTH = 38 + AVERAGE_LOG2;
    localparam COUNT_WIDTH = AVERAGE_LOG2 > 0 ? AVERAGE_LOG2 : 1;
    localparam [COUNT_WIDTH-1:0] FIRST_FRAME_COUNT = 1;
    reg [SUM_WIDTH+37:0] power_memory [0:N-1];
    reg [SUM_WIDTH+37:0] previous_power;
    reg [97:0] group_meta;
    reg [63:0] next_tick;
    reg [COUNT_WIDTH-1:0] next_frame;
    reg first_frame, report_frame;
    wire starts_frame = in_bin == 0;
    wire restarts_group = AVERAGE_LOG2 == 0 || next_frame == 0 ||
                          in_meta[97:34] != next_tick || in_meta[33:2] != group_meta[33:2];
    wire [97:0] incoming_meta = restarts_group ? in_meta :
                                 {group_meta[97:2], group_meta[1:0] | in_meta[1:0]};
    wire first = starts_frame ? restarts_group : first_frame;
    wire report = AVERAGE_LOG2 == 0 || (starts_frame ?
                  !restarts_group && (&next_frame) : report_frame);

    reg pending, pending_first, pending_report;
    reg [LOG_N-1:0] pending_bin;
    reg [37:0] pending_power;
    reg [97:0] pending_meta;
    wire [SUM_WIDTH-1:0] extended = {{AVERAGE_LOG2{1'b0}}, pending_power};
    wire [SUM_WIDTH-1:0] sum = pending_first ? extended : previous_power[SUM_WIDTH+37:38] + extended;
    wire [37:0] peak = pending_first || pending_power > previous_power[37:0] ?
                       pending_power : previous_power[37:0];
    wire [37:0] mean;

    if (AVERAGE_LOG2 == 0) begin : no_average
        assign mean = sum;
    end else begin : average
        wire [AVERAGE_LOG2-1:0] remainder = sum[AVERAGE_LOG2-1:0];
        wire [AVERAGE_LOG2-1:0] half = {1'b1, {(AVERAGE_LOG2-1){1'b0}}};
        wire round_up = remainder > half || (remainder == half && sum[AVERAGE_LOG2]);
        assign mean = sum[SUM_WIDTH-1:AVERAGE_LOG2] + {37'd0, round_up};
    end

    always @(posedge clk)
        if (in_valid)
            previous_power <= power_memory[in_bin];

    always @(posedge clk)
        if (pending && !reset)
            power_memory[pending_bin] <= {sum, peak};

    always @(posedge clk)
        if (reset) begin
            next_frame <= 0;
            pending <= 0;
            out_valid <= 0;
        end else begin
            pending <= in_valid;
            out_valid <= pending && pending_report;
            if (in_valid) begin
                if (starts_frame) begin
                    group_meta <= incoming_meta;
                    next_tick <= in_meta[97:34] + TICK_STRIDE;
                    next_frame <= restarts_group ? FIRST_FRAME_COUNT : next_frame + 1'b1;
                    first_frame <= first;
                    report_frame <= report;
                end
                pending_first <= first;
                pending_report <= report;
                pending_bin <= in_bin;
                pending_power <= in_power;
                pending_meta <= starts_frame ? incoming_meta : group_meta;
            end
            if (pending && pending_report) begin
                out_bin <= pending_bin;
                out_meta <= pending_meta;
                out_mean <= mean;
                out_peak <= peak;
            end
        end
endmodule
