// SPDX-License-Identifier: LGPL-3.0-or-later
// Synchronise the PPS inputs and only forward genuine edges of the selected source.
module b210_pps #(
    parameter INTERNAL_CLOCK_HZ = 100000000
) (
    input wire bus_clk, bus_rst,
    input wire [1:0] requested_source,
    input wire radio_clk, radio_rst,
    input wire gps_pps, external_pps,
    input wire auto_enable,
    output wire [2:0] auto_status,
    output reg selected_pps = 0,
    output reg [1:0] active_source = 0,
    output wire [383:0] health_words
);
    wire internal_pps;
    pps_generator #(.CLK_FREQ(INTERNAL_CLOCK_HZ), .PIPELINE("OUT")) pps_gen
      (.clk(bus_clk), .reset(1'b0), .pps(internal_pps));

    wire [2:0] source_level;
    synchronizer gps_sync
      (.clk(radio_clk), .rst(radio_rst), .in(gps_pps), .out(source_level[0]));
    synchronizer external_sync
      (.clk(radio_clk), .rst(radio_rst), .in(external_pps), .out(source_level[1]));
    synchronizer internal_sync
      (.clk(radio_clk), .rst(radio_rst), .in(internal_pps), .out(source_level[2]));

    // A transition between one-hot codes can temporarily read as zero
    // or as having two bits set. Hold the active source on either code.
    reg [3:0] source_request = 4'b0001;
    wire [3:0] source_request_sync;
    reg [1:0] manual_source = 0;
    always @(posedge bus_clk)
      source_request <= bus_rst ? 4'b0001 : (4'b0001 << requested_source);
    synchronizer #(.WIDTH(4), .INITIAL_VAL(4'b0001)) select_sync
      (.clk(radio_clk), .rst(radio_rst), .in(source_request), .out(source_request_sync));
    always @(posedge radio_clk) begin
      if (radio_rst)
        manual_source <= 0;
      else case (source_request_sync)
        4'b0001: manual_source <= 0;
        4'b0010: manual_source <= 1;
        4'b0100: manual_source <= 2;
        4'b1000: manual_source <= 3;
        default: ;
      endcase
    end

    // Wait for a low sample after reset or selection. An input that is
    // already high must fall and rise before it can update device time.
    reg [2:0] sync_ready = 0;
    always @(posedge radio_clk)
      if (radio_rst)
        sync_ready <= 0;
      else
        sync_ready <= {sync_ready[1:0], 1'b1};

    wire [3:0] levels = {1'b0, source_level};
    reg armed = 0;
    wire [2:0] source_rise;
    // Derive the one-second reference from the independent 100 MHz
    // generator measured by the same radio clock as the two inputs.
    wire [31:0] nominal = health_words[287:256];
    wire [31:0] low_limit = nominal - (nominal >> 3);
    wire [31:0] high_limit = nominal + (nominal >> 3);
    wire [31:0] timeout = nominal + (nominal >> 1);
    wire [1:0] qualified, valid_interval;
    assign auto_status = {qualified[1], qualified[0], auto_enable};
    wire [1:0] next_source = !auto_enable ? manual_source :
                             qualified[0] ? 2'd0 : qualified[1] ? 2'd1 : 2'd3;

    reg [31:0] output_age = 32'hffffffff;
    wire forward_edge = next_source == active_source && active_source != 3 &&
                        armed && source_rise[active_source] &&
                        (!auto_enable || (active_source < 2 && valid_interval[active_source[0]] &&
                                          output_age >= nominal - (nominal >> 2)));
    always @(posedge radio_clk)
      if (radio_rst || !sync_ready[2])
        output_age <= 32'hffffffff;
      else if (forward_edge)
        output_age <= 0;
      else if (!(&output_age))
        output_age <= output_age + 1'b1;

    genvar q;
    generate for (q = 0; q < 2; q = q + 1) begin : qualify_input
      b210_pps_qualifier qualifier
        (.clk(radio_clk), .rst(radio_rst || !sync_ready[2]), .rise(source_rise[q]),
         .enabled(nominal != 0), .low_limit(low_limit), .high_limit(high_limit),
         .timeout(timeout), .period(health_words[q*128 +: 32]),
         .age(health_words[(q*128+64) +: 32]), .qualified(qualified[q]),
         .valid_interval(valid_interval[q]));
    end endgenerate

    always @(posedge radio_clk) begin
      if (radio_rst || !sync_ready[2]) begin
        active_source <= 0;
        selected_pps <= 0;
        armed <= 0;
      end else if (next_source != active_source) begin
        active_source <= next_source;
        selected_pps <= 0;
        armed <= 0;
      end else if (!levels[active_source]) begin
        selected_pps <= 0;
        armed <= 1;
      end else if (forward_edge) begin
        selected_pps <= 1;
      end
    end

    genvar n;
    generate for (n = 0; n < 3; n = n + 1) begin : source_monitor
      b210_pps_monitor monitor (
        .clk(radio_clk), .rst(radio_rst || !sync_ready[2]), .level(source_level[n]), .rise(source_rise[n]),
        .period_word(health_words[(n*128) +: 64]), .age_word(health_words[(n*128+64) +: 64])
      );
    end endgenerate
endmodule

module b210_pps_monitor (
    input wire clk, rst, level,
    output wire rise,
    output wire [63:0] period_word, age_word
);
    reg delayed = 0, seen_low = 0, seen_edge = 0;
    reg [31:0] count = 0, period = 0, age = 32'hffffffff;
    wire [31:0] elapsed = (&age) ? age : age + 1'b1;
    assign rise = seen_low && level && !delayed;
    assign period_word = {count, period};
    assign age_word = {count, age};

    always @(posedge clk) begin
      if (rst) begin
        delayed <= 0;
        seen_low <= 0;
        seen_edge <= 0;
        count <= 0;
        period <= 0;
        age <= 32'hffffffff;
      end else begin
        delayed <= level;
        if (!level)
          seen_low <= 1;
        if (rise) begin
          count <= count + 1'b1;
          seen_edge <= 1;
          period <= seen_edge ? elapsed : 32'd0;
          age <= 0;
        end else begin
          age <= elapsed;
        end
      end
    end
endmodule

// Two successive measured intervals are required to acquire a source.
// A missing or out-of-range pulse clears its history.
module b210_pps_qualifier (
    input wire clk, rst, rise, enabled,
    input wire [31:0] low_limit, high_limit, timeout, period, age,
    output wire qualified, valid_interval
);
    reg check_period = 0;
    reg [1:0] consecutive = 0;
    assign qualified = consecutive == 2;
    // Before the next edge is recorded, age is one less than its interval.
    assign valid_interval = enabled && age >= low_limit - 1'b1 && age < high_limit;

    always @(posedge clk) begin
      check_period <= rise;
      if (rst || !enabled || age > timeout) begin
        consecutive <= 0;
        if (rst || !enabled)
          check_period <= 0;
      end else if (check_period) begin
        if (period < low_limit || period > high_limit)
          consecutive <= 0;
        else if (consecutive != 2)
          consecutive <= consecutive + 1'b1;
      end
    end
endmodule
