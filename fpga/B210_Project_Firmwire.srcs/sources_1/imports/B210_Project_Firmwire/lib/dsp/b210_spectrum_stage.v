// SPDX-License-Identifier: LGPL-3.0-or-later
// One buffered radix-2 FFT stage. A bank takes N clocks to fill
// and takes N/2 clocks to issue all butterflies into the pipeline.
module b210_spectrum_stage #(
    parameter LOG_N = 10,
    parameter STAGE = 0,
    parameter TWIDDLE_FILE = "spectrum_twiddle.mem"
) (
    input wire clk, reset, in_valid,
    input wire [37:0] in_data,
    input wire [97:0] in_meta,
    output reg out_valid,
    output wire [37:0] out_data,
    output reg [97:0] out_meta,
    output reg schedule_error
);
    localparam N = 1 << LOG_N;
    localparam [LOG_N-1:0] HALF_MASK = (1 << STAGE) - 1;
    localparam TWIDDLE_SHIFT = LOG_N - 1 - STAGE;

    reg fill_bank, work_bank, drain_bank, active;
    reg [LOG_N-1:0] fill_index, drain_index;
    reg [LOG_N-2:0] work_index;
    reg [1:0] ready, clipped;
    reg [97:0] metadata [0:1];
    wire [LOG_N-1:0] work_full = {1'b0, work_index};
    wire [LOG_N-1:0] within_span = work_full & HALF_MASK;
    wire [LOG_N-1:0] twiddle_address_full = within_span << TWIDDLE_SHIFT;
    wire [LOG_N-2:0] twiddle_address = twiddle_address_full[LOG_N-2:0];
    wire last_work = &work_index;
    wire filling_last = in_valid && (&fill_index);
    wire draining = ready[drain_bank];
    wire [LOG_N-1:0] fill_address;
    genvar bit_index, bank;
    integer step;
    for (bit_index = 0; bit_index < LOG_N; bit_index = bit_index + 1) begin : addresses
        assign fill_address[bit_index] = STAGE == 0 ?
            fill_index[LOG_N-1-bit_index] : fill_index[bit_index];
    end

    function [LOG_N-2:0] compact(input [LOG_N-1:0] address);
        reg [LOG_N-1:0] reduced;
        begin
            reduced = ((address >> (STAGE + 1)) << STAGE) | (address & HALF_MASK);
            compact = reduced[LOG_N-2:0];
        end
    endfunction

    reg [35:0] twiddle [0:N/2-1];
    initial $readmemh(TWIDDLE_FILE, twiddle);
    reg [35:0] weight;
    reg sampled;
    reg [LOG_N-2:0] result_address [0:3];
    reg [1:0] result_tag [0:3];

    wire [37:0] a_read [0:1], b_read [0:1], sum_read [0:1], diff_read [0:1];
    wire [18:0] sum_i, sum_q, diff_i, diff_q;
    wire result_valid, result_overflow;
    wire [37:0] a = a_read[result_tag[0][0]];
    wire [37:0] b = b_read[result_tag[0][0]];
    wire result_bank = result_tag[3][0];
    wire result_last = result_tag[3][1];
    reg output_bank, output_half;
    assign out_data = output_half ? diff_read[output_bank] : sum_read[output_bank];

    b210_spectrum_butterfly butterfly (
        .clk(clk), .reset(reset), .in_valid(sampled),
        .a_i(a[37:19]), .a_q(a[18:0]), .b_i(b[37:19]), .b_q(b[18:0]),
        .w_i(weight[35:18]), .w_q(weight[17:0]),
        .out_valid(result_valid), .overflow(result_overflow),
        .sum_i(sum_i), .sum_q(sum_q), .diff_i(diff_i), .diff_q(diff_q)
    );

    for (bank = 0; bank < 2; bank = bank + 1) begin : buffers
        localparam BANK = bank != 0;
        // The stage bit chooses the operand half. Each half has one
        // synchronous RAM port. Filling and computing use opposite banks,
        // as do result writes and output reads.
        reg [37:0] input_a [0:N/2-1], input_b [0:N/2-1];
        reg [37:0] output_sum [0:N/2-1], output_diff [0:N/2-1];
        reg [37:0] first, second, emitted_sum, emitted_diff;
        assign a_read[bank] = first;
        assign b_read[bank] = second;
        assign sum_read[bank] = emitted_sum;
        assign diff_read[bank] = emitted_diff;

        wire fill = in_valid && fill_bank == BANK;
        wire compute = active && work_bank == BANK;
        wire write_sum = fill && !fill_address[STAGE];
        wire write_diff = fill && fill_address[STAGE];
        wire store = result_valid && result_bank == BANK;
        wire emit = draining && drain_bank == BANK;
        wire [LOG_N-2:0] sum_input_addr = write_sum ? compact(fill_address) : work_index;
        wire [LOG_N-2:0] diff_input_addr = write_diff ? compact(fill_address) : work_index;
        wire [LOG_N-2:0] output_addr = store ? result_address[3] : compact(drain_index);

        always @(posedge clk)
            if (write_sum || compute) begin
                if (write_sum)
                    input_a[sum_input_addr] <= in_data;
                else
                    first <= input_a[sum_input_addr];
            end

        always @(posedge clk)
            if (write_diff || compute) begin
                if (write_diff)
                    input_b[diff_input_addr] <= in_data;
                else
                    second <= input_b[diff_input_addr];
            end

        always @(posedge clk)
            if (store || emit) begin
                if (store)
                    output_sum[output_addr] <= {sum_i, sum_q};
                else
                    emitted_sum <= output_sum[output_addr];
            end

        always @(posedge clk)
            if (store || emit) begin
                if (store)
                    output_diff[output_addr] <= {diff_i, diff_q};
                else
                    emitted_diff <= output_diff[output_addr];
            end
    end

    always @(posedge clk) begin
        if (reset) begin
            fill_bank <= 0;
            work_bank <= 0;
            drain_bank <= 0;
            fill_index <= 0;
            work_index <= 0;
            drain_index <= 0;
            ready <= 0;
            clipped <= 0;
            active <= 0;
            sampled <= 0;
            out_valid <= 0;
            schedule_error <= 0;
        end else begin
            sampled <= active;
            if (active) begin
                weight <= twiddle[twiddle_address];
                result_address[0] <= work_index;
                result_tag[0] <= {last_work, work_bank};
                work_index <= work_index + 1'b1;
                if (last_work)
                    active <= 0;
                if (in_valid && fill_bank == work_bank)
                    schedule_error <= 1;
            end
            for (step = 1; step < 4; step = step + 1) begin
                result_address[step] <= result_address[step-1];
                result_tag[step] <= result_tag[step-1];
            end

            if (in_valid)
                fill_index <= fill_index + 1'b1;
            if (filling_last) begin
                if (active)
                    schedule_error <= 1;
                fill_bank <= !fill_bank;
                work_bank <= fill_bank;
                work_index <= 0;
                active <= 1;
                metadata[fill_bank] <= in_meta;
                clipped[fill_bank] <= in_meta[0];
            end
            if (result_valid) begin
                if (ready[result_bank])
                    schedule_error <= 1;
                clipped[result_bank] <= clipped[result_bank] || result_overflow;
                if (result_last)
                    ready[result_bank] <= 1;
            end

            out_valid <= draining;
            if (draining) begin
                output_bank <= drain_bank;
                output_half <= drain_index[STAGE];
                out_meta <= {metadata[drain_bank][97:1], clipped[drain_bank]};
                drain_index <= drain_index + 1'b1;
                if (&drain_index) begin
                    drain_bank <= !drain_bank;
                    ready[drain_bank] <= 0;
                end
            end
        end
    end
endmodule
