// SPDX-License-Identifier: LGPL-3.0-or-later
// Radio resets and bus reset must flush the same stream.
module capability_spectrum_pair_to_c0 #(
    parameter [31:0] SID = 32'hc0,
    parameter ENABLE_ZOOM = 0,
    parameter USER_SETTINGS = 0
)(
    input wire [1:0] radio_clk, radio_reset,
    input wire bus_clk, bus_reset,
    input wire fast_clk, fast_reset,
    input wire [1:0][31:0] phase_step,
    output wire [1:0] zoom_input_overflow, zoom_fast_overflow,
    input wire [1:0] enable,
    input wire [1:0] user_write,
    input wire [1:0][7:0] user_address,
    input wire [1:0][31:0] user_data,
    output wire [1:0] settings_pending, settings_rejected,
    output wire [1:0][63:0] settings_status,
    input wire [1:0] config_valid,
    output wire [1:0] config_ready,
    output wire [1:0] config_error,
    input wire [1:0][1:0] config_fft,
    input wire [1:0][1:0] config_zoom,
    input wire [1:0][15:0] config_averages,
    input wire [1:0][31:0] config_period_ticks,
    input wire [1:0] config_hann,
    input wire [1:0] config_wide_codes,
    input wire [1:0] config_peak,
    input wire [1:0][25:0] config_mean_offset_q16,
    input wire [1:0][25:0] config_peak_offset_q16,
    input wire [1:0] peak_reset_request,
    output wire [1:0][1:0] active_zoom,
    output wire [1:0][31:0] epoch,
    input wire [1:0] sample_valid,
    input wire [1:0][11:0] sample_i,
    input wire [1:0][11:0] sample_q,
    input wire [1:0][63:0] sample_tick,
    input wire [63:0] ordinary_data, narrowband_data,
    input wire ordinary_valid, ordinary_last, narrowband_valid, narrowband_last,
    output wire ordinary_ready, narrowband_ready,
    output wire [63:0] out_data,
    output wire out_valid, out_last,
    input wire out_ready
);
    localparam INPUT_WIDTH = ENABLE_ZOOM ? 16 : 12;
    wire [2:0][63:0] extension_data;
    wire [2:0] extension_valid, extension_last, extension_ready;
    assign extension_data[0] = narrowband_data;
    assign extension_valid[0] = narrowband_valid;
    assign extension_last[0] = narrowband_last;
    assign narrowband_ready = extension_ready[0];

    for (genvar channel = 0; channel < 2; channel++) begin : channels
        wire  radio_config_valid;
        wire [1:0]  radio_config_fft;
        wire [1:0]  radio_config_zoom;
        wire [15:0]  radio_config_averages;
        wire [31:0]  radio_config_period_ticks;
        wire  radio_config_hann;
        wire  radio_config_wide_codes;
        wire  radio_config_peak;
        wire signed [25:0]  radio_config_mean_offset_q16;
        wire signed [25:0]  radio_config_peak_offset_q16;
        wire  radio_peak_reset_request;
        assign settings_pending[channel] = radio_config_valid || !config_ready[channel];
        assign settings_status[channel] = USER_SETTINGS ?
            {24'h433244, 6'b0, settings_rejected[channel], settings_pending[channel], epoch[channel]} : 64'b0;
        if (USER_SETTINGS) begin : settings
            capability_spectrum_user_settings adapter (
                .clk(radio_clk[channel]), .reset(radio_reset[channel]),
                .write(user_write[channel]), .address(user_address[channel]), .data(user_data[channel]),
                .config_ready(config_ready[channel]), .config_error(config_error[channel]),
                .rejected(settings_rejected[channel]),
                .config_valid(radio_config_valid),
                .config_fft(radio_config_fft),
                .config_zoom(radio_config_zoom),
                .config_averages(radio_config_averages),
                .config_period_ticks(radio_config_period_ticks),
                .config_hann(radio_config_hann),
                .config_wide_codes(radio_config_wide_codes),
                .config_peak(radio_config_peak),
                .config_mean_offset_q16(radio_config_mean_offset_q16),
                .config_peak_offset_q16(radio_config_peak_offset_q16),
                .peak_reset_request(radio_peak_reset_request)
            );
        end else begin : external_settings
            assign settings_rejected[channel] = 0;
            assign radio_config_valid = config_valid[channel];
            assign radio_config_fft = config_fft[channel];
            assign radio_config_zoom = config_zoom[channel];
            assign radio_config_averages = config_averages[channel];
            assign radio_config_period_ticks = config_period_ticks[channel];
            assign radio_config_hann = config_hann[channel];
            assign radio_config_wide_codes = config_wide_codes[channel];
            assign radio_config_peak = config_peak[channel];
            assign radio_config_mean_offset_q16 = config_mean_offset_q16[channel];
            assign radio_config_peak_offset_q16 = config_peak_offset_q16[channel];
            assign radio_peak_reset_request = peak_reset_request[channel];
        end

        wire fft_valid;
        wire signed [INPUT_WIDTH-1:0] fft_i, fft_q;
        wire [63:0] fft_tick;
        if (ENABLE_ZOOM) begin : zoom_path
            capability_spectrum_zoom_frontend zoom_frontend (
                .radio_clk(radio_clk[channel]), .radio_reset(radio_reset[channel]),
                .fast_clk(fast_clk), .fast_reset(fast_reset), .zoom(active_zoom[channel]),
                .phase_step(phase_step[channel]), .sample_valid(sample_valid[channel]),
                .sample_i(sample_i[channel]), .sample_q(sample_q[channel]), .sample_tick(sample_tick[channel]),
                .output_valid(fft_valid), .output_i(fft_i), .output_q(fft_q), .output_tick(fft_tick),
                .input_overflow(zoom_input_overflow[channel]), .fast_overflow(zoom_fast_overflow[channel])
            );
        end else begin : direct_path
            assign fft_valid = sample_valid[channel];
            assign fft_i = sample_i[channel];
            assign fft_q = sample_q[channel];
            assign fft_tick = sample_tick[channel];
            assign zoom_input_overflow[channel] = 0;
            assign zoom_fast_overflow[channel] = 0;
        end

        capability_spectrum_radio_to_c0 #(
            .SID(SID), .CHANNEL(channel == 1), .INPUT_WIDTH(INPUT_WIDTH)
        ) spectrum (
            .clk(radio_clk[channel]), .reset(radio_reset[channel]),
            .enable(enable[channel]),
            .config_valid(radio_config_valid),
            .config_ready(config_ready[channel]),
            .config_error(config_error[channel]),
            .config_fft(radio_config_fft),
            .config_zoom(radio_config_zoom),
            .config_averages(radio_config_averages),
            .config_period_ticks(radio_config_period_ticks),
            .config_hann(radio_config_hann),
            .config_wide_codes(radio_config_wide_codes),
            .config_peak(radio_config_peak),
            .config_mean_offset_q16(radio_config_mean_offset_q16),
            .config_peak_offset_q16(radio_config_peak_offset_q16),
            .peak_reset_request(radio_peak_reset_request),
            .active_zoom(active_zoom[channel]),
            .epoch(epoch[channel]),
            .sample_valid(fft_valid), .sample_i(fft_i), .sample_q(fft_q), .sample_tick(fft_tick),
            .active_fft(), .active_hann(), .active_wide_codes(), .active_peak(),
            .active_averages(), .active_period_ticks(), .report_done(),
            .c0_tdata(extension_data[channel+1]), .c0_tvalid(extension_valid[channel+1]),
            .c0_tlast(extension_last[channel+1]), .c0_tready(extension_ready[channel+1]),
            .bus_clk(bus_clk), .bus_reset(bus_reset)
        );
    end

    capability_c0_output_mux mux (.clk(bus_clk), .reset(bus_reset), .*);
endmodule
