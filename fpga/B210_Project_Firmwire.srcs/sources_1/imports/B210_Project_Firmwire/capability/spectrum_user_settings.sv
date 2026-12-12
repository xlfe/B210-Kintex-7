// SPDX-License-Identifier: LGPL-3.0-or-later
// One radio's staged user settings. Addresses are local to radio_legacy,
// separate from b200_core settings addresses.
module capability_spectrum_user_settings (
    input wire clk, reset,
    input wire write,
    input wire [7:0] address,
    input wire [31:0] data,
    output reg config_valid,
    input wire config_ready, config_error,
    output wire [1:0] config_fft, config_zoom,
    output wire [15:0] config_averages,
    output wire [31:0] config_period_ticks,
    output wire config_hann, config_wide_codes, config_peak,
    output wire signed [25:0] config_mean_offset_q16, config_peak_offset_q16,
    output reg peak_reset_request,
    output reg rejected
);
    localparam [22:0] DEFAULT_PROFILE = {1'b0, 1'b1, 1'b1, 16'd16, 2'd0, 2'd3};
    reg [22:0] profile;
    reg [31:0] period_ticks;
    reg [25:0] mean_offset, peak_offset;
    reg [106:0] submitted;

    assign {config_peak, config_wide_codes, config_hann, config_averages,
            config_zoom, config_fft, config_period_ticks,
            config_mean_offset_q16, config_peak_offset_q16} = submitted;

    always @(posedge clk) begin
        if (reset) begin
            profile <= DEFAULT_PROFILE;
            period_ticks <= 2240000;
            mean_offset <= 7102189;
            peak_offset <= 6313057;
            submitted <= 0;
            config_valid <= 0;
            peak_reset_request <= 0;
            rejected <= 0;
        end else begin
            peak_reset_request <= 0;
            if (config_valid && config_ready)
                config_valid <= 0;
            if (write) begin
                case (address)
                    56: if (data[31:23] == 0) profile <= data[22:0];
                        else rejected <= 1;
                    57: period_ticks <= data;
                    58: if (data[31:26] == {6{data[25]}}) mean_offset <= data[25:0];
                        else rejected <= 1;
                    59: if (data[31:26] == {6{data[25]}}) peak_offset <= data[25:0];
                        else rejected <= 1;
                    60: if (data == 1) begin
                        if (config_valid && !config_ready)
                            rejected <= 1;
                        else begin
                            submitted <= {profile, period_ticks, mean_offset, peak_offset};
                            config_valid <= 1;
                        end
                    end else if (data == 2)
                        peak_reset_request <= 1;
                    else if (data == 4)
                        rejected <= 0;
                    else
                        rejected <= 1;
                    default: ;
                endcase
            end
            if (config_error)
                rejected <= 1;
        end
    end
endmodule
