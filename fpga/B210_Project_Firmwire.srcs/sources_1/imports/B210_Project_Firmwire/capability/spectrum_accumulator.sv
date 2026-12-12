// SPDX-License-Identifier: LGPL-3.0-or-later
// Accept power bins in natural order. The caller changes settings or
// clears peak only between complete reports, after the pipeline drains.
module capability_spectrum_accumulator (
    input wire clk, reset,
    input wire [1:0] fft_code,
    input wire [15:0] averages,
    input wire peak_enable, clear_peak,
    input wire input_valid,
    output wire input_ready,
    input wire [11:0] input_bin,
    input wire [37:0] input_power,
    output wire output_valid,
    input wire output_ready,
    output wire [11:0] output_bin,
    output wire [53:0] output_sum,
    output wire [37:0] output_peak,
    output wire [15:0] output_averages,
    output wire output_last
);
    wire [11:0] last_bin = (13'd512 << fft_code) - 1'b1;
    reg [15:0] block_index;
    reg peak_fresh;
    (* ram_style = "block" *) reg [91:0] memory [0:4095];
    reg [91:0] previous;
    reg pending, pending_first, pending_clear_peak, pending_report, pending_last;
    reg pending_peak_enable;
    reg [11:0] pending_bin;
    reg [37:0] pending_power;
    reg [15:0] pending_averages;

    wire retire = pending && (!pending_report || output_ready);
    wire accept = input_ready && input_valid;
    assign input_ready = !reset && (!pending || retire);
    assign output_valid = !reset && pending && pending_report;
    assign output_bin = pending_bin;
    assign output_sum = {16'b0, pending_power} + (pending_first ? 54'b0 : previous[91:38]);
    assign output_peak = !pending_peak_enable ? 38'b0 :
        pending_clear_peak || pending_power > previous[37:0] ? pending_power : previous[37:0];
    assign output_averages = pending_averages;
    assign output_last = output_valid && pending_last;

    always @(posedge clk) begin
        if (accept)
            previous <= memory[input_bin];
        if (!reset && retire)
            memory[pending_bin] <= {output_sum, output_peak};
    end

    always @(posedge clk) begin
        if (reset) begin
            block_index <= 0;
            peak_fresh <= 1;
            pending <= 0;
        end else begin
            if (retire)
                pending <= 0;
            if (clear_peak)
                peak_fresh <= 1;
            if (accept) begin
                pending <= 1;
                pending_first <= block_index == 0;
                pending_clear_peak <= peak_fresh || clear_peak;
                pending_report <= block_index == averages - 1'b1;
                pending_last <= input_bin == last_bin;
                pending_peak_enable <= peak_enable;
                pending_bin <= input_bin;
                pending_power <= input_power;
                pending_averages <= averages;
                if (input_bin == last_bin) begin
                    block_index <= block_index == averages - 1'b1 ? 16'b0 : block_index + 1'b1;
                    peak_fresh <= 0;
                end
            end
        end
    end
endmodule
