// SPDX-License-Identifier: LGPL-3.0-or-later
module b210_spectrum_fft #(
    parameter LOG_N = 10,
    parameter WINDOW_FILE = "spectrum_window.mem",
    parameter TWIDDLE_FILE = "spectrum_twiddle.mem"
) (
    input wire clk, reset, in_valid,
    input wire signed [11:0] in_i, in_q,
    input wire [63:0] in_tick,
    input wire [31:0] in_tag,
    output wire out_valid,
    output reg [LOG_N-1:0] out_bin,
    output reg [37:0] out_power,
    output reg [97:0] out_meta,
    output wire schedule_error
);
    localparam N = 1 << LOG_N;
    reg [16:0] window [0:N-1];
    initial $readmemh(WINDOW_FILE, window);
    reg [LOG_N-1:0] sample_index, bin_index;
    reg [63:0] frame_tick;
    reg [31:0] frame_tag;
    reg rail_seen;
    wire rail = in_i == -12'sd2048 || in_i == 12'sd2047 ||
                in_q == -12'sd2048 || in_q == 12'sd2047;
    reg sampled, window_valid, power_valid;
    reg signed [11:0] sample_i, sample_q;
    reg signed [17:0] weight;
    reg [97:0] sample_meta, window_meta;
    reg signed [29:0] product_i, product_q;
    wire [LOG_N:0] valid;
    wire [37:0] data [0:LOG_N];
    wire [97:0] meta [0:LOG_N];
    wire [LOG_N-1:0] errors;
    wire signed [18:0] fft_i = data[LOG_N][37:19];
    wire signed [18:0] fft_q = data[LOG_N][18:0];
    wire [37:0] power_i = fft_i * fft_i;
    wire [37:0] power_q = fft_q * fft_q;

    function [18:0] window_round(input signed [29:0] code);
        reg signed [29:0] base;
        begin
            base = code >>> 10;
            window_round = base[18:0] + {18'd0, code[9] && ((|code[8:0]) || base[0])};
        end
    endfunction

    assign valid[0] = window_valid;
    assign data[0] = {window_round(product_i), window_round(product_q)};
    assign meta[0] = window_meta;
    assign out_valid = power_valid;
    assign schedule_error = |errors;

    genvar n;
    for (n = 0; n < LOG_N; n = n + 1) begin : stages
        b210_spectrum_stage #(.LOG_N(LOG_N), .STAGE(n), .TWIDDLE_FILE(TWIDDLE_FILE)) stage (
            .clk(clk), .reset(reset), .in_valid(valid[n]), .in_data(data[n]),
            .in_meta(meta[n]), .out_valid(valid[n+1]), .out_data(data[n+1]),
            .out_meta(meta[n+1]), .schedule_error(errors[n])
        );
    end

    always @(posedge clk)
        if (reset) begin
            sample_index <= 0;
            bin_index <= 0;
            rail_seen <= 0;
            sampled <= 0;
            window_valid <= 0;
            power_valid <= 0;
        end else begin
            sampled <= in_valid;
            window_valid <= sampled;
            power_valid <= valid[LOG_N];
            if (in_valid) begin
                sample_index <= sample_index + 1'b1;
                weight <= {1'b0, window[sample_index]};
                sample_i <= in_i;
                sample_q <= in_q;
                if (sample_index == 0) begin
                    frame_tick <= in_tick;
                    frame_tag <= in_tag;
                    rail_seen <= rail;
                    sample_meta <= {in_tick, in_tag, rail, 1'b0};
                end else begin
                    rail_seen <= rail_seen || rail;
                    sample_meta <= {frame_tick, frame_tag, rail_seen || rail, 1'b0};
                end
            end
            if (sampled) begin
                product_i <= sample_i * weight;
                product_q <= sample_q * weight;
                window_meta <= sample_meta;
            end
            if (valid[LOG_N]) begin
                out_power <= power_i + power_q;
                out_bin <= bin_index;
                out_meta <= meta[LOG_N];
                bin_index <= bin_index + 1'b1;
            end
        end
endmodule
