// SPDX-License-Identifier: LGPL-3.0-or-later
// Convert a power or power sum to a signed dB code. Subtract the
// calibration and, for sums, the averaging term in the caller's offset.
module capability_spectrum_db_code #(
    parameter LOG_FILE = "spectrum_log_q16.mem",
    parameter TAG_BITS = 1
)(
    input wire clk, reset,
    input wire input_valid,
    output wire input_ready,
    input wire [53:0] input_power,
    input wire signed [25:0] input_offset_q16,
    input wire input_wide,
    input wire [TAG_BITS-1:0] input_tag,
    output reg output_valid,
    input wire output_ready,
    output reg signed [15:0] output_code,
    output reg [TAG_BITS-1:0] output_tag
);
    localparam signed [18:0] DB_PER_OCTAVE_Q16 = 19'sd197283;
    reg [17:0] mantissa_db [0:1023];
    initial $readmemh(LOG_FILE, mantissa_db);

    reg [5:0] exponent;
    // Align the leading 1 to bit 53, then use the next ten bits.
    always @* begin
        exponent = 0;
        for (integer bit_index = 0; bit_index < 54; bit_index++)
            if (input_power[bit_index])
                exponent = bit_index;
    end
    wire [53:0] normalised = input_power << (6'd53 - exponent);

    reg address_valid, log_valid;
    reg [9:0] address;
    reg [5:0] address_exponent, log_exponent;
    reg signed [25:0] address_offset, log_offset;
    reg address_zero, log_zero, address_wide, log_wide;
    reg [17:0] log_mantissa;
    reg [TAG_BITS-1:0] address_tag, log_tag;

    wire output_advance = !output_valid || output_ready;
    wire log_advance = !log_valid || output_advance;
    wire address_advance = !address_valid || log_advance;
    assign input_ready = !reset && address_advance;

    wire signed [26:0] octave = $signed({1'b0, log_exponent}) * DB_PER_OCTAVE_Q16;
    wire signed [26:0] corrected = octave + $signed({9'b0, log_mantissa}) -
                                    $signed({log_offset[25], log_offset});
    wire signed [26:0] wide_floor = corrected >>> 8;
    wire signed [26:0] narrow_floor = corrected >>> 16;
    wire wide_round_up = corrected[7] && ((|corrected[6:0]) || wide_floor[0]);
    wire narrow_round_up = corrected[15] && ((|corrected[14:0]) || narrow_floor[0]);
    wire signed [26:0] rounded = log_wide ?
        wide_floor + $signed({26'b0, wide_round_up}) :
        narrow_floor + $signed({26'b0, narrow_round_up});
    wire signed [26:0] upper = log_wide ? 27'sd32767 : 27'sd127;
    wire signed [26:0] lower = log_wide ? -27'sd32768 : -27'sd128;

    always @(posedge clk) begin
        if (reset) begin
            address_valid <= 0;
            log_valid <= 0;
            output_valid <= 0;
        end else begin
            if (address_advance) begin
                address_valid <= input_valid;
                if (input_valid) begin
                    address <= normalised[52:43];
                    address_exponent <= exponent;
                    address_offset <= input_offset_q16;
                    address_zero <= input_power == 0;
                    address_wide <= input_wide;
                    address_tag <= input_tag;
                end
            end
            if (log_advance) begin
                log_valid <= address_valid;
                if (address_valid) begin
                    log_mantissa <= mantissa_db[address];
                    log_exponent <= address_exponent;
                    log_offset <= address_offset;
                    log_zero <= address_zero;
                    log_wide <= address_wide;
                    log_tag <= address_tag;
                end
            end
            if (output_advance) begin
                output_valid <= log_valid;
                if (log_valid) begin
                    output_tag <= log_tag;
                    output_code <= log_zero || rounded < lower ? lower[15:0] :
                                   rounded > upper ? upper[15:0] : rounded[15:0];
                end
            end
        end
    end
endmodule
