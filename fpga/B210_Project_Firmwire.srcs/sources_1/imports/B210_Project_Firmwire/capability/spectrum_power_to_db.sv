// SPDX-License-Identifier: LGPL-3.0-or-later
// Natural-order complex FFT bins in, tagged signed dB codes out.
// Change settings and clear peak only after the previous report drains.
module capability_spectrum_power_to_db #(
    parameter LOG_FILE = "spectrum_log_q16.mem"
)(
    input wire clk, reset,
    input wire [1:0] fft_code,
    input wire [15:0] averages,
    input wire peak_enable, clear_peak, wide_codes,
    input wire signed [25:0] mean_offset_q16, peak_offset_q16,
    input wire input_valid,
    output wire input_ready,
    input wire [11:0] input_bin,
    input wire signed [18:0] input_i, input_q,
    output wire output_valid,
    input wire output_ready,
    output wire [11:0] output_bin,
    output wire output_peak, output_last,
    output wire signed [15:0] output_code
);
    reg power_valid;
    reg [11:0] power_bin;
    reg [37:0] i_squared, q_squared;
    wire [37:0] power = i_squared + q_squared;
    wire power_ready;
    assign input_ready = !reset && (!power_valid || power_ready);

    always @(posedge clk) begin
        if (reset)
            power_valid <= 0;
        else if (input_ready) begin
            power_valid <= input_valid;
            if (input_valid) begin
                power_bin <= input_bin;
                i_squared <= input_i * input_i;
                q_squared <= input_q * input_q;
            end
        end
    end

    wire report_valid, report_ready, report_last;
    wire [11:0] report_bin;
    wire [53:0] report_sum;
    wire [37:0] report_peak;
    capability_spectrum_accumulator accumulator (
        .clk(clk), .reset(reset), .fft_code(fft_code), .averages(averages),
        .peak_enable(peak_enable), .clear_peak(clear_peak),
        .input_valid(power_valid), .input_ready(power_ready), .input_bin(power_bin),
        .input_power(power), .output_valid(report_valid), .output_ready(report_ready),
        .output_bin(report_bin), .output_sum(report_sum), .output_peak(report_peak),
        .output_averages(), .output_last(report_last));

    reg send_peak;
    wire encode_ready;
    assign report_ready = encode_ready && (!peak_enable || send_peak);
    always @(posedge clk) begin
        if (reset)
            send_peak <= 0;
        else if (report_valid && encode_ready)
            send_peak <= peak_enable && !send_peak;
    end
    capability_spectrum_db_code #(.LOG_FILE(LOG_FILE), .TAG_BITS(14)) encoder (
        .clk(clk), .reset(reset), .input_valid(report_valid), .input_ready(encode_ready),
        .input_power(send_peak ? {16'b0, report_peak} : report_sum),
        .input_offset_q16(send_peak ? peak_offset_q16 : mean_offset_q16),
        .input_wide(wide_codes),
        .input_tag({report_bin, send_peak, report_last && (!peak_enable || send_peak)}),
        .output_valid(output_valid), .output_ready(output_ready), .output_code(output_code),
        .output_tag({output_bin, output_peak, output_last}));
endmodule
