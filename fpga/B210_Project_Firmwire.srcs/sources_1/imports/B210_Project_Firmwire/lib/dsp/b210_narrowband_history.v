// Banked history for one full-rate narrowband receiver.
// Keep rate_select stable throughout each contiguous input epoch.
module b210_narrowband_history #(
  parameter COEFF_MEM = "narrowband_fir.mem",
  parameter DISTRIBUTED_BANKS = 2
)(
  input wire clk,
  input wire reset,
  input wire restart,
  input wire in_valid,
  input wire [1:0] rate_select,
  input wire signed [31:0] mixed_i,
  input wire signed [31:0] mixed_q,
  input wire [63:0] mixed_tick,
  output wire out_valid,
  output wire [63:0] out_tick,
  output wire signed [15:0] out_i,
  output wire signed [15:0] out_q
);
  wire [6:0] decimation = rate_select == 0 ? 7'd28 :
                          rate_select == 1 ? 7'd56 : 7'd112;
  wire [7:0] coefficient_base = rate_select == 0 ? 8'd0 :
                                rate_select == 1 ? 8'd28 : 8'd84;
  wire [63:0] group_delay = {57'd0, decimation} << 3;
  wire clear = reset || restart || !in_valid || rate_select == 3;

  reg [6:0] phase;
  reg [4:0] write_bank, filled;
  wire final_phase = phase == decimation - 1;

  reg [63:0] aperture_tick, aperture_rom, direct_sample;
  reg [4:0] bank_rom;
  reg valid_rom, first_rom, last_rom;
  (* rom_style = "distributed" *) reg [206:0] coefficient_rom [0:195];
  reg [206:0] coefficient_row;
  initial $readmemh(COEFF_MEM, coefficient_rom);

  always @(posedge clk) begin
    if (clear) begin
      phase <= 0;
      write_bank <= 0;
      filled <= 0;
      valid_rom <= 0;
    end else begin
      if (final_phase) begin
        phase <= 0;
        write_bank <= write_bank == 16 ? 0 : write_bank + 1;
        if (filled < 16)
          filled <= filled + 1;
      end else
        phase <= phase + 1;

      valid_rom <= filled == 16;
    end
    if (phase == 0)
      aperture_tick <= mixed_tick - group_delay;
    aperture_rom <= phase == 0 ? mixed_tick - group_delay : aperture_tick;
    bank_rom <= write_bank;
    direct_sample <= {mixed_i, mixed_q};
    first_rom <= phase == 0;
    last_rom <= final_phase;
    coefficient_row <= coefficient_rom[coefficient_base + {1'b0, phase}];
  end

  wire [63:0] bank_data [0:16];
  genvar bank;
  generate
    for (bank = 0; bank < 17; bank = bank + 1) begin : history
      localparam [4:0] BANK = bank;
      wire [4:0] age = write_bank >= BANK ? write_bank - BANK : write_bank + 5'd17 - BANK;
      wire [6:0] reverse_phase = decimation - phase;
      wire [6:0] address = phase != 0 && age <= 8 ? reverse_phase : phase;
      localparam RAM_STYLE = bank < DISTRIBUTED_BANKS ? "distributed" : "block";
      (* ram_style = RAM_STYLE *) reg [63:0] samples [0:111];
      reg [63:0] read_data;
      always @(posedge clk) begin
        if (!clear && write_bank == BANK)
          samples[phase] <= {mixed_i, mixed_q};
        read_data <= samples[address];
      end
      assign bank_data[bank] = read_data;
    end
  endgenerate

  function [4:0] previous_bank(input [4:0] head, input [4:0] age);
    begin
      previous_bank = head >= age ? head - age : head + 5'd17 - age;
    end
  endfunction

  wire [255:0] a_i, a_q, b_i, b_q;
  genvar lane;
  generate
    for (lane = 0; lane < 8; lane = lane + 1) begin : select_pair
      localparam [4:0] YOUNG = lane;
      localparam [4:0] OLD = 16 - lane;
      wire [4:0] young_age = first_rom ? YOUNG : YOUNG + 5'd1;
      wire [63:0] a = first_rom && lane == 0 ? direct_sample : bank_data[previous_bank(bank_rom, young_age)];
      wire [63:0] b = bank_data[previous_bank(bank_rom, OLD)];
      assign a_i[lane*32+:32] = a[63:32];
      assign a_q[lane*32+:32] = a[31:0];
      assign b_i[lane*32+:32] = b[63:32];
      assign b_q[lane*32+:32] = b[31:0];
    end
  endgenerate
  wire [63:0] centre = bank_data[previous_bank(bank_rom, 5'd8)];

  b210_narrowband_fir_mac mac (
    .clk(clk), .reset(reset || restart), .in_valid(valid_rom), .first(first_rom), .last(last_rom),
    .aperture_tick(aperture_rom), .first_i(a_i), .first_q(a_q), .second_i(b_i), .second_q(b_q),
    .coefficients(coefficient_row[183:0]),
    .centre_i(first_rom ? centre[63:32] : 32'd0), .centre_q(first_rom ? centre[31:0] : 32'd0),
    .centre_coefficient(coefficient_row[206:184]),
    .out_valid(out_valid), .out_tick(out_tick), .out_i(out_i), .out_q(out_q)
  );
endmodule
