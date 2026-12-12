// Passive radio-0 receive bank and its leased C0 transport.
module b210_narrowband_radio (
  input wire radio_clk, radio_rst,
  input wire bus_clk, bus_rst, lease,
  input wire [23:0] adc,
  input wire [63:0] tick,
  input wire [40:0] settings_write,
  input wire [7:0] settings_slot,
  output wire [63:0] settings_readback,
  output wire busy,
  output wire [63:0] out_data,
  output wire out_valid, out_last,
  input wire out_ready
);
  wire radio_reset, radio_enabled, bus_enabled, closing, bus_busy;
  wire [7:0] seal, seal_ready, barriers_drained;
  wire [7:0] configure, enable, receiver_valid;
  wire [15:0] rate;
  wire [255:0] phase_step, phase_seed, epoch, out_epoch, dropped;
  wire [511:0] receiver_tick;
  wire [127:0] receiver_i, receiver_q;
  wire local_reset = radio_reset || radio_rst;
  wire [7:0] block_valid, block_barrier, block_ready, iq_valid, iq_ready;
  wire [255:0] block_sequence, block_epoch, block_dropped;
  wire [511:0] block_tick, iq_pair;
  wire [63:0] block_decimation;
  assign busy = closing || bus_busy;

  b210_narrowband_lease session (
    .bus_clk(bus_clk), .bus_reset(bus_rst), .lease(lease), .barriers_drained(barriers_drained),
    .bus_enabled(bus_enabled), .closing(closing), .radio_clk(radio_clk),
    .radio_reset(radio_reset), .radio_enabled(radio_enabled), .seal_ready(seal_ready), .seal(seal)
  );

  b210_narrowband_control settings (
    .clk(radio_clk), .reset(local_reset), .write(settings_write[40]),
    .address(settings_write[39:32]), .value(settings_write[31:0]),
    .slot(settings_slot), .dropped(dropped), .readback(settings_readback),
    .configure(configure), .enable(enable), .rate(rate),
    .phase_step(phase_step), .phase_seed(phase_seed), .epoch(epoch)
  );

  b210_narrowband_receivers receivers (
    .clk(radio_clk), .reset(local_reset), .in_valid(radio_enabled),
    .sample_i(adc[23:12]), .sample_q(adc[11:0]), .sample_tick(tick),
    .configure(configure), .enable(enable), .rate_select(rate),
    .phase_step(phase_step), .phase_seed(phase_seed), .epoch(epoch),
    .out_valid(receiver_valid), .out_tick(receiver_tick), .out_epoch(out_epoch),
    .out_i(receiver_i), .out_q(receiver_q)
  );

  genvar n;
  generate
    for (n = 0; n < 8; n = n + 1) begin : channel
      wire [1:0] rate_code = rate[2*n+:2];
      wire [7:0] decimation = rate_code == 0 ? 8'd28 : rate_code == 1 ? 8'd56 : 8'd112;
      b210_narrowband_block_fifo queue (
        .radio_clk(radio_clk), .radio_reset(radio_reset),
        .enabled(radio_enabled && !local_reset && enable[n] && !configure[n]),
        .seal(seal[n]), .seal_ready(seal_ready[n]), .in_valid(receiver_valid[n]),
        .in_iq({receiver_q[16*n+:16], receiver_i[16*n+:16]}),
        .in_tick(receiver_tick[64*n+:64]), .in_epoch(out_epoch[32*n+:32]),
        .in_decimation(decimation), .dropped_samples(dropped[32*n+:32]),
        .bus_clk(bus_clk), .bus_reset(bus_rst), .block_valid(block_valid[n]),
        .block_barrier(block_barrier[n]), .block_ready(block_ready[n]),
        .block_sequence(block_sequence[32*n+:32]), .block_epoch(block_epoch[32*n+:32]),
        .block_dropped(block_dropped[32*n+:32]), .block_tick(block_tick[64*n+:64]),
        .block_decimation(block_decimation[8*n+:8]),
        .iq_valid(iq_valid[n]), .iq_ready(iq_ready[n]), .iq_pair(iq_pair[64*n+:64])
      );
    end
  endgenerate

  b210_narrowband_bus transport (
    .clk(bus_clk), .reset(bus_rst), .enabled(bus_enabled), .block_valid(block_valid),
    .block_barrier(block_barrier), .barriers_drained(barriers_drained), .block_ready(block_ready),
    .block_sequence(block_sequence), .block_epoch(block_epoch), .block_dropped(block_dropped),
    .block_tick(block_tick), .block_decimation(block_decimation),
    .iq_valid(iq_valid), .iq_ready(iq_ready), .iq_pair(iq_pair), .busy(bus_busy),
    .out_data(out_data), .out_valid(out_valid), .out_last(out_last), .out_ready(out_ready)
  );
endmodule
