// SPDX-License-Identifier: LGPL-3.0-or-later
// In-place radix-2 DIT. Load input in bit-reversed order. Bank parity
// makes the two addresses of every butterfly land in distinct banks.
module capability_spectrum_fft_schedule (
    input wire clk, reset,
    input wire start,
    output wire start_ready,
    input wire [1:0] fft_code,
    output wire issue_valid,
    input wire issue_ready,
    output wire [11:0] operand_a, operand_b,
    output wire [10:0] twiddle_address,
    output wire bank_a, bank_b,
    output wire last_in_stage,
    input wire stage_written,
    output wire transform_done
);
    enum reg [1:0] {IDLE, ISSUE, FENCE} state;
    reg [3:0] log_n, stage;
    reg [10:0] ordinal;

    wire [11:0] span = 12'd1 << stage;
    wire [11:0] index = {1'b0, ordinal};
    wire [11:0] low = index & (span - 1'b1);
    wire [11:0] last_ordinal = (12'd1 << (log_n - 1'b1)) - 1'b1;

    assign operand_a = ((index & ~(span - 1'b1)) << 1) | low;
    assign operand_b = operand_a | span;
    assign twiddle_address = low[10:0] << (4'd11 - stage);
    assign bank_a = ^operand_a;
    assign bank_b = !bank_a;
    assign start_ready = !reset && state == IDLE;
    assign issue_valid = !reset && state == ISSUE;
    assign last_in_stage = issue_valid && index == last_ordinal;
    // The consumer asserts stage_written only when the last issued
    // butterfly has written both results to RAM.
    assign transform_done = !reset && state == FENCE && stage_written &&
                            stage == log_n - 1'b1;

    always @(posedge clk) begin
        if (reset) begin
            state <= IDLE;
        end else case (state)
            IDLE: if (start) begin
                log_n <= 4'd9 + {2'b0, fft_code};
                stage <= 0;
                ordinal <= 0;
                state <= ISSUE;
            end
            ISSUE: if (issue_ready) begin
                if (last_in_stage)
                    state <= FENCE;
                else
                    ordinal <= ordinal + 1'b1;
            end
            FENCE: if (stage_written) begin
                if (transform_done) begin
                    state <= IDLE;
                end else begin
                    stage <= stage + 1'b1;
                    ordinal <= 0;
                    state <= ISSUE;
                end
            end
            default: state <= IDLE;
        endcase
    end
endmodule
