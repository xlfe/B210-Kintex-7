// Stage three words per receiver and apply them with a final mode write.
module b210_narrowband_control (
  input wire clk,
  input wire reset,
  input wire write,
  input wire [7:0] address,
  input wire [31:0] value,
  input wire [7:0] slot,
  input wire [255:0] dropped,
  output wire [63:0] readback,
  output wire [7:0] configure, enable,
  output wire [15:0] rate,
  output wire [255:0] phase_step, phase_seed, epoch
);
  wire [63:0] read_words [0:15];
  wire [1:0] requested_rate = value[2:1];
  wire [31:0] phase_limit = requested_rate == 0 ? 32'h7b6db6db :
                            requested_rate == 1 ? 32'h7db6db6d : 32'h7edb6db6;
  assign readback = slot[7:4] == 2 ? read_words[slot[3:0]] : 64'd0;

  genvar n;
  generate
    for (n = 0; n < 8; n = n + 1) begin : channel
      localparam [7:0] BASE = 64 + 4*n;
      reg [31:0] staged_step, staged_seed, staged_epoch, active_step, active_epoch;
      reg [2:0] active_mode;
      wire [31:0] magnitude = staged_step[31] ? -staged_step : staged_step;
      assign configure[n] = !reset && write && address == BASE + 3 &&
                            value[31:3] == 0 && requested_rate != 3 &&
                            (!value[0] || magnitude <= phase_limit);
      assign enable[n] = configure[n] ? value[0] : active_mode[0];
      assign rate[n*2+:2] = configure[n] ? requested_rate : active_mode[2:1];
      assign phase_step[n*32+:32] = staged_step;
      assign phase_seed[n*32+:32] = staged_seed;
      assign epoch[n*32+:32] = staged_epoch;
      assign read_words[2*n] = {active_epoch, active_step};
      assign read_words[2*n+1] = {dropped[n*32+:32], 29'd0, active_mode};

      always @(posedge clk) begin
        if (reset) begin
          staged_step <= 0;
          staged_seed <= 0;
          staged_epoch <= 0;
          active_step <= 0;
          active_epoch <= 0;
          active_mode <= 0;
        end else begin
          if (write && address == BASE)
            staged_step <= value;
          if (write && address == BASE + 1)
            staged_seed <= value;
          if (write && address == BASE + 2)
            staged_epoch <= value;
          if (configure[n]) begin
            active_step <= staged_step;
            active_epoch <= staged_epoch;
            active_mode <= value[2:0];
          end
        end
      end
    end
  endgenerate
endmodule
