// SPDX-License-Identifier: LGPL-3.0-or-later
// Input is already windowed and scaled to the C2a signed 19-bit code.
// Output is the natural-order complex FFT before computing power.
module capability_spectrum_fft_core #(
    parameter TWIDDLE_FILE = "spectrum_twiddle_4096.mem"
)(
    input wire clk, reset,
    input wire start,
    output wire start_ready,
    input wire [1:0] fft_code,
    input wire input_valid,
    output wire input_ready,
    input wire [37:0] input_iq,
    output reg output_valid,
    input wire output_ready,
    output wire [37:0] output_iq,
    output reg [11:0] output_index,
    output wire output_last,
    output reg clipped
);
    enum reg [1:0] {IDLE, LOAD, COMPUTE, OUTPUT} state;
    reg [1:0] size_code;
    reg [12:0] count;
    wire [12:0] length = 13'd512 << size_code;
    wire load = input_ready && input_valid;
    wire compute_start = load && count == length - 1'b1;
    wire output_read = state == OUTPUT && count < length && (!output_valid || output_ready);
    wire [11:0] natural_address = count[11:0];
    wire [11:0] reversed, load_address;
    for (genvar bit_index = 0; bit_index < 12; bit_index++) begin : reverse_bits
        assign reversed[bit_index] = natural_address[11-bit_index];
    end
    assign load_address = reversed >> (2'd3 - size_code);
    assign start_ready = !reset && state == IDLE;
    assign input_ready = !reset && state == LOAD;
    assign output_last = output_valid && {1'b0, output_index} == length - 1'b1;

    wire issue, last_in_stage, transform_done;
    wire [11:0] a, b;
    wire [10:0] twiddle_index;
    wire a_bank;
    reg operands_valid, operand_bank, output_bank;
    reg [35:0] weights [0:2047];
    reg [35:0] weight;
    initial $readmemh(TWIDDLE_FILE, weights);

    wire result_valid, overflow;
    wire [18:0] sum_i, sum_q, diff_i, diff_q;
    reg [24:0] tags [0:3];
    wire [11:0] write_a = tags[3][24:13];
    wire [11:0] write_b = tags[3][12:1];
    wire last_write = result_valid && tags[3][0];
    wire write_a_bank = ^write_a;
    wire [37:0] bank_data [0:1];
    wire [37:0] operand_a = bank_data[operand_bank];
    wire [37:0] operand_b = bank_data[!operand_bank];
    assign output_iq = bank_data[output_bank];

    capability_spectrum_fft_schedule schedule (
        .clk(clk), .reset(reset), .start(compute_start), .start_ready(), .fft_code(size_code),
        .issue_valid(issue), .issue_ready(1'b1), .operand_a(a), .operand_b(b),
        .twiddle_address(twiddle_index), .bank_a(a_bank), .bank_b(),
        .last_in_stage(last_in_stage), .stage_written(last_write),
        .transform_done(transform_done));

    b210_spectrum_butterfly butterfly (
        .clk(clk), .reset(reset), .in_valid(operands_valid),
        .a_i(operand_a[37:19]), .a_q(operand_a[18:0]),
        .b_i(operand_b[37:19]), .b_q(operand_b[18:0]),
        .w_i(weight[35:18]), .w_q(weight[17:0]),
        .out_valid(result_valid), .overflow(overflow),
        .sum_i(sum_i), .sum_q(sum_q), .diff_i(diff_i), .diff_q(diff_q));

    for (genvar bank = 0; bank < 2; bank++) begin : banks
        localparam BANK = bank != 0;
        (* ram_style = "block" *) reg [37:0] data [0:2047];
        reg [37:0] data_out;
        wire read_enable = issue || (output_read && (^natural_address) == BANK);
        wire [10:0] read_row = issue ? (a_bank == BANK ? a[10:0] : b[10:0]) : natural_address[10:0];
        wire write_enable = result_valid || (load && (^load_address) == BANK);
        wire [10:0] write_row = load ? load_address[10:0] :
                                write_a_bank == BANK ? write_a[10:0] : write_b[10:0];
        wire [37:0] write_word = load ? input_iq :
                                 write_a_bank == BANK ? {sum_i, sum_q} : {diff_i, diff_q};
        assign bank_data[bank] = data_out;
        always @(posedge clk) begin
            if (read_enable)
                data_out <= data[read_row];
            if (write_enable && !reset)
                data[write_row] <= write_word;
        end
    end

    always @(posedge clk) begin
        if (reset) begin
            state <= IDLE;
            operands_valid <= 0;
            output_valid <= 0;
            clipped <= 0;
        end else begin
            operands_valid <= issue;
            if (issue) begin
                weight <= weights[twiddle_index];
                operand_bank <= a_bank;
                tags[0] <= {a, b, last_in_stage};
            end
            for (integer delay = 1; delay < 4; delay++)
                tags[delay] <= tags[delay-1];
            if (overflow)
                clipped <= 1;
            case (state)
                IDLE: if (start) begin
                    size_code <= fft_code;
                    count <= 0;
                    clipped <= 0;
                    state <= LOAD;
                end
                LOAD: if (load) begin
                    count <= count + 1'b1;
                    if (compute_start)
                        state <= COMPUTE;
                end
                COMPUTE: if (transform_done) begin
                    count <= 0;
                    state <= OUTPUT;
                end
                OUTPUT: begin
                    if (output_read) begin
                        output_index <= natural_address;
                        output_bank <= ^natural_address;
                        output_valid <= 1;
                        count <= count + 1'b1;
                    end else if (output_ready) begin
                        output_valid <= 0;
                        if (output_last)
                            state <= IDLE;
                    end
                end
                default: state <= IDLE;
            endcase
        end
    end
endmodule
