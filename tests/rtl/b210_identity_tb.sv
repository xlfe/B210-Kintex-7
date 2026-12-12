`timescale 1ns/1ps
module b210_identity_tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg [31:0] input_0 = 32'hdeadbeef, input_1 = 32'habcd1234;
  integer impulses = 0;
  always @(negedge clk)
    if (radio_1.rx_fe == 32'h40000000)
      impulses = impulses + 1;
  reg rst = 1, valid = 0, last = 0;
  reg [63:0] command = 0;
  reg [63:0] reply_0, reply_1, reply_control;
  wire auto_owner, auto_nonowner;
  wire [40:0] narrowband_write;
  wire [7:0] narrowband_slot;
  wire [63:0] narrowband_readback;
  wire [23:0] narrowband_iq;
  reg [63:0] reply_narrowband;
  reg ref_healthy = 1;
  reg [63:0] ref_period = {32'd7, 32'd100000002};
  localparam [383:0] PPS_WORDS = {64'd106, 64'd105, 64'd104, 64'd103, 64'd102, 64'd101};
  localparam [63:0] BUILD_ID = 64'h123456789abcdef1;

  // Exercise the actual radio readback and settings registers without
  // elaborating the unrelated vendor DSP and transport IP.
  radio_legacy #(.USER_SETTINGS(1), .B210_EXTENSION(1), .B210_BUILD_ID(BUILD_ID))
      radio_0(.radio_clk(clk), .radio_rst(rst), .rx(input_0), .pps_auto_request(auto_nonowner));
  radio_legacy #(.USER_SETTINGS(1), .B210_EXTENSION(1), .B210_BUILD_ID(BUILD_ID),
                 .B210_RX_PATTERN(1), .B210_RX_CIC(1), .B210_TX_CIC(1), .B210_RX_CORDIC(1), .B210_RX_PRESCALE(1), .B210_RX_OUTPUT(1), .B210_TX_OUTPUT(1),
                 .B210_PPS_HEALTH(1), .B210_PPS_AUTO(1), .B210_PPS_AUTO_OWNER(1), .B210_ADC_MONITOR(1), .B210_REFERENCE_CLOCK(1))
      radio_1(.radio_clk(clk), .radio_rst(rst), .rx(input_1),
              .pps_active_source(2'd2), .pps_health_words(PPS_WORDS),
              .reference_period_word(ref_period), .reference_healthy(ref_healthy),
              .pps_auto_status({2'b10, auto_owner}), .pps_auto_request(auto_owner));
  radio_legacy #(.USER_SETTINGS(1), .B210_EXTENSION(1), .B210_NARROWBAND(1),
                 .B210_RX_PATTERN(1), .B210_RX_CIC(1), .B210_TX_CIC(1), .B210_RX_CORDIC(1),
                 .B210_RX_PRESCALE(1), .B210_RX_OUTPUT(1), .B210_TX_OUTPUT(1),
                 .B210_PPS_HEALTH(1), .B210_PPS_AUTO(1), .B210_ADC_MONITOR(1),
                 .B210_REFERENCE_CLOCK(1), .B210_CIC_COMPENSATION(1), .B210_WIDEBAND_RX(1),
                 .B210_SPECTRUM(1), .B210_BUILD_ID(BUILD_ID))
      narrowband(.radio_clk(clk), .radio_rst(rst), .rx(input_0), .narrowband_iq(narrowband_iq),
                 .narrowband_write(narrowband_write), .narrowband_slot(narrowband_slot),
                 .narrowband_readback(narrowband_readback));
  b210_narrowband_control narrowband_control (
      .clk(clk), .reset(rst), .write(narrowband_write[40]), .address(narrowband_write[39:32]),
      .value(narrowband_write[31:0]), .slot(narrowband_slot), .dropped(256'd0),
      .readback(narrowband_readback));
  radio_legacy #(.USER_SETTINGS(0))
      control(.radio_clk(clk), .radio_rst(rst));

  task write_register(input [7:0] addr, input [31:0] word);
    @(negedge clk);
    command = 64'h8000001000040050;
    last = 0;
    valid = 1;
    @(negedge clk);
    command = {24'd0, addr, word};
    last = 1;
    @(negedge clk);
    valid = 0;
    wait (radio_0.resp_tlast_r && radio_0.resp_tvalid_r);
    if (!radio_1.resp_tlast_r || !radio_1.resp_tvalid_r ||
        !control.resp_tlast_r || !control.resp_tvalid_r)
      $fatal(1, "Radio response timing mismatch");
    reply_0 = radio_0.resp_tdata_r;
    reply_1 = radio_1.resp_tdata_r;
    reply_control = control.resp_tdata_r;
    if (!narrowband.resp_tlast_r || !narrowband.resp_tvalid_r)
      $fatal(1, "Narrowband control response timing mismatch");
    reply_narrowband = narrowband.resp_tdata_r;
    @(negedge clk);
  endtask

  task read_identity(input [7:0] slot, input [63:0] expected);
    write_register(255, slot);
    write_register(32, 7);
    if (reply_0 !== expected || reply_1 !== (slot == 1 ? 64'h4232314b0001000b :
                      slot == 2 ? 64'd4095 : expected) || reply_control !== 0)
      $fatal(1, "Identity slot %d readback disagreement", slot);
  endtask

  task set_pattern(input [31:0] mode);
    write_register(253, 8);
    write_register(254, mode);
  endtask

  task check_mode(input [63:0] expected);
    write_register(255, 4);
    write_register(32, 7);
    if (reply_0 !== 0 || reply_1 !== expected || reply_control !== 0)
      $fatal(1, "Mode readback disagrees for expected mode %0d", expected);
  endtask

  task set_cic(input [31:0] mode);
    write_register(253, 32);
    write_register(254, mode);
  endtask

  task check_cic(input [63:0] expected);
    write_register(255, 16);
    write_register(32, 7);
    if (reply_0 !== 0 || reply_1 !== expected || reply_control !== 0)
      $fatal(1, "CIC mode readback disagrees for expected mode %0d", expected);
  endtask

  task set_tx_cic(input [31:0] mode);
    write_register(253, 34);
    write_register(254, mode);
  endtask

  task check_tx_cic(input [63:0] expected);
    write_register(255, 17);
    write_register(32, 7);
    if (reply_0 !== 0 || reply_1 !== expected || reply_control !== 0)
      $fatal(1, "TX CIC mode readback disagrees for expected mode %0d", expected);
  endtask

  task set_cordic(input [31:0] mode);
    write_register(253, 36);
    write_register(254, mode);
  endtask

  task check_cordic(input [63:0] expected);
    write_register(255, 18);
    write_register(32, 7);
    if (reply_0 !== 0 || reply_1 !== expected || reply_control !== 0)
      $fatal(1, "CORDIC mode readback disagrees for expected mode %0d", expected);
  endtask

  task set_prescale(input [31:0] mode);
    write_register(253, 42);
    write_register(254, mode);
  endtask

  task check_prescale(input [63:0] expected);
    write_register(255, 21);
    write_register(32, 7);
    if (reply_0 !== 0 || reply_1 !== expected || reply_control !== 0)
      $fatal(1, "Pre-scaler readback disagrees for expected mode %0d", expected);
  endtask

  task set_output_rounding(input [31:0] mode);
    write_register(253, 44);
    write_register(254, mode);
  endtask

  task check_output_rounding(input [63:0] expected);
    write_register(255, 22);
    write_register(32, 7);
    if (reply_0 !== 0 || reply_1 !== expected || reply_control !== 0)
      $fatal(1, "RX output rounding readback disagrees for mode %0d", expected);
  endtask

  task set_tx_output_rounding(input [31:0] mode);
    write_register(253, 46);
    write_register(254, mode);
  endtask

  task check_tx_output_rounding(input [63:0] expected);
    write_register(255, 23);
    write_register(32, 7);
    if (reply_0 !== 0 || reply_1 !== expected || reply_control !== 0)
      $fatal(1, "TX output rounding readback disagrees for mode %0d", expected);
  endtask

  reg pattern_write = 0;
  reg [31:0] pattern_command = 0;
  wire [31:0] pattern_sample;
  b210_rx_pattern pattern_unit(
    .clk(clk), .rst(rst), .configure(pattern_write), .command(pattern_command),
    .samples_in(32'h12345678), .samples_out(pattern_sample), .mode()
  );

  task load_pattern(input [31:0] mode);
    @(negedge clk);
    pattern_write = 1;
    pattern_command = mode;
    @(negedge clk);
    pattern_write = 0;
  endtask

  task expect_sample(input [31:0] expected);
    if (pattern_sample !== expected)
      $fatal(1, "Sample %h does not match expected %h", pattern_sample, expected);
    @(negedge clk);
  endtask

  initial begin
    #25000 $fatal(1, "Control simulation timeout");
  end

  initial begin
    force radio_0.ctrl_tdata_proc = command;
    force radio_0.ctrl_tlast_proc = last;
    force radio_0.ctrl_tvalid_proc = valid;
    force radio_0.resp_tready_r = 1'b1;
    force radio_1.ctrl_tdata_proc = command;
    force radio_1.ctrl_tlast_proc = last;
    force radio_1.ctrl_tvalid_proc = valid;
    force radio_1.resp_tready_r = 1'b1;
    force narrowband.ctrl_tdata_proc = command;
    force narrowband.ctrl_tlast_proc = last;
    force narrowband.ctrl_tvalid_proc = valid;
    force narrowband.resp_tready_r = 1'b1;
    force narrowband.loopback = 1'b0;
    force control.ctrl_tdata_proc = command;
    force control.ctrl_tlast_proc = last;
    force control.ctrl_tvalid_proc = valid;
    force control.resp_tready_r = 1'b1;
    force radio_0.loopback = 1'b0;
    force radio_1.loopback = 1'b0;
    repeat (2) @(negedge clk);
    rst = 0;

    force radio_1.run_tx = 1'b0;
    check_tx_output_rounding(0);
    set_tx_output_rounding(1);
    check_tx_output_rounding(1);
    set_tx_output_rounding(2);
    check_tx_output_rounding(1);
    force radio_1.run_tx = 1'b1;
    set_tx_output_rounding(0);
    check_tx_output_rounding(1);
    force radio_1.run_tx = 1'b0;
    set_tx_output_rounding(0);
    check_tx_output_rounding(0);
    release radio_1.run_tx;

    write_register(21, 32'ha5a55a5a);
    write_register(32, 0);
    if (reply_0 !== reply_control || reply_1 !== reply_control ||
        reply_control !== 64'h00000000a5a55a5a)
      $fatal(1, "Legacy test register readback changed");

    read_identity(1, 64'h4232314b00010000);
    if (reply_narrowband !== 64'h4232314b0001000f)
      $fatal(1, "Narrowband ABI was not advertised");
    read_identity(2, 1);
    if (reply_narrowband !== 64'hffff || narrowband_iq !== 24'hdeabee)
      $fatal(1, "Narrowband capability or sample tap disagrees");
    write_register(253, 92);
    write_register(254, 32'hfcde1234);
    write_register(253, 94);
    write_register(254, 32'h76543210);
    write_register(253, 95);
    write_register(254, 3);
    write_register(255, 46);
    write_register(32, 7);
    if (reply_narrowband !== 64'h76543210fcde1234 || reply_0 !== 0 || reply_1 !== 0)
      $fatal(1, "Narrowband user-register route disagrees");
    write_register(253, 52);
    write_register(254, 32'hca5e1234);
    write_register(255, 26);
    write_register(32, 7);
    if (reply_narrowband[63:32] !== 32'hca5e1234)
      $fatal(1, "Combined spectrum tag readback disagrees");
    force narrowband.run_rx = 1'b0;
    set_cic(1);
    write_register(255, 16);
    write_register(32, 7);
    if (reply_narrowband !== 1)
      $fatal(1, "Combined CIC mode readback disagrees");
    set_cic(0);
    release narrowband.run_rx;
    read_identity(3, BUILD_ID);
    read_identity(255, 0);
    write_register(255, 19);
    write_register(32, 7);
    if (reply_0 !== 0 || reply_1 !== ref_period || reply_control !== 0)
      $fatal(1, "Reference period slot readback disagrees");
    write_register(255, 20);
    write_register(32, 7);
    if (reply_0 !== 0 || reply_1 !== {32'd7, 32'd1} || reply_control !== 0)
      $fatal(1, "Reference status slot readback disagrees");
    @(negedge clk);
    ref_healthy = 0;
    write_register(32, 7);
    if (reply_1 !== {32'd7, 32'd0})
      $fatal(1, "Reference health update missing");
    // UHD writes twice to the user settings bus to fill scratch slot 0.
    write_register(253, 0);
    write_register(254, 32'h89abcdef);
    write_register(253, 1);
    write_register(254, 32'h01234567);
    read_identity(0, 64'h0123456789abcdef);
    // A user write outside the scratch registers cannot overwrite identity.
    write_register(253, 6);
    write_register(254, 32'd0);
    read_identity(3, BUILD_ID);
    @(negedge clk);
    rst = 1;
    repeat (2) @(negedge clk);
    rst = 0;
    read_identity(0, 0);
    read_identity(3, BUILD_ID);
    force radio_1.run_rx = 1'b0;
    check_cic(0);
    set_cic(1);
    check_cic(1);
    set_cic(32'h80000000);
    check_cic(1);
    force radio_1.run_rx = 1'b1;
    set_cic(0);
    check_cic(1);
    force radio_1.run_rx = 1'b0;
    set_cic(0);
    check_cic(0);
    release radio_1.run_rx;
    force radio_1.run_tx = 1'b0;
    check_tx_cic(0);
    set_tx_cic(1);
    check_tx_cic(1);
    check_cic(0);
    set_tx_cic(2);
    check_tx_cic(1);
    force radio_1.run_tx = 1'b1;
    set_tx_cic(0);
    check_tx_cic(1);
    force radio_1.run_tx = 1'b0;
    set_tx_cic(0);
    check_tx_cic(0);
    release radio_1.run_tx;
    force radio_1.run_rx = 1'b0;
    check_cordic(0);
    set_cordic(1);
    check_cordic(1);
    check_cic(0);
    check_tx_cic(0);
    set_cordic(2);
    check_cordic(1);
    force radio_1.run_rx = 1'b1;
    set_cordic(0);
    check_cordic(1);
    force radio_1.run_rx = 1'b0;
    set_cordic(0);
    check_cordic(0);
    check_prescale(0);
    set_prescale(1);
    check_prescale(1);
    check_cordic(0);
    set_prescale(2);
    check_prescale(1);
    force radio_1.run_rx = 1'b1;
    set_prescale(0);
    check_prescale(1);
    force radio_1.run_rx = 1'b0;
    set_prescale(0);
    check_prescale(0);
    check_output_rounding(0);
    set_output_rounding(1);
    check_output_rounding(1);
    check_prescale(0);
    set_output_rounding(2);
    check_output_rounding(1);
    force radio_1.run_rx = 1'b1;
    set_output_rounding(0);
    check_output_rounding(1);
    force radio_1.run_rx = 1'b0;
    set_output_rounding(0);
    check_output_rounding(0);
    release radio_1.run_rx;
    for (integer slot = 5; slot <= 11; slot = slot + 1) begin
      write_register(255, slot);
      write_register(32, 7);
      if (reply_0 !== 0 || reply_control !== 0 ||
          reply_1 !== (slot == 5 ? 64'd2 : PPS_WORDS[(slot-6)*64 +: 64]))
        $fatal(1, "PPS health slot %0d readback disagreement", slot);
    end
    write_register(253, 9);
    write_register(254, 1);
    write_register(255, 12);
    write_register(32, 7);
    if (reply_1 !== 5 || auto_owner !== 1 || auto_nonowner !== 0)
      $fatal(1, "Automatic PPS control/readback or ownership");
    write_register(253, 9);
    write_register(254, 2);
    if (auto_owner !== 1) $fatal(1, "Invalid automatic PPS write");
    write_register(253, 9);
    write_register(254, 0);
    if (auto_owner !== 0) $fatal(1, "Manual PPS mode could not be restored");
    check_mode(0);
    if (radio_1.rx_fe !== input_1) $fatal(1, "Reset bypass");
    set_pattern(1);
    check_mode(1);
    if (radio_0.rx_fe !== input_0 || radio_1.rx_fe !== 32'h4000e000)
      $fatal(1, "Constant pattern or radio isolation");
    set_pattern(32'h8000_0000);
    check_mode(1);
    set_pattern(2);
    check_mode(2);
    if (impulses != 1 || radio_1.rx_fe !== 0) $fatal(1, "Impulse length");
    set_pattern(0);
    check_mode(0);
    input_1 = 32'h76351234;
    #1;
    if (radio_1.rx_fe !== input_1) $fatal(1, "Bypass adds latency");
    force radio_1.tx = 32'h4567890a;
    force radio_1.loopback = 1'b1;
    #1;
    if (radio_1.rx_fe !== 32'h4567890a) $fatal(1, "Legacy loopback bypass");
    // Enable telemetry while the legacy transmit loopback is active.
    // Only the raw converter input is counted.
    input_1 = 32'h80007ff0;
    write_register(253, 26);
    write_register(254, 1);
    repeat (4) @(negedge clk);
    if (radio_1.rx_fe !== 32'h4567890a || radio_0.rx_fe !== input_0)
      $fatal(1, "ADC telemetry changed the sample path");
    write_register(253, 26);
    write_register(254, 3);
    write_register(255, 13);
    write_register(32, 7);
    if (reply_0 !== 0 || reply_control !== 0 || reply_1 !== 64'h10000000f)
      $fatal(1, "ADC monitor status or radio isolation");
    write_register(255, 14);
    write_register(32, 7);
    if (!reply_1[31:0] || reply_1[31:0] !== reply_1[63:32])
      $fatal(1, "Signed rails were not counted on both lanes");
    write_register(255, 15);
    write_register(32, 7);
    if (reply_1[23:0] !== 24'h7ff800 || !reply_1[63:32])
      $fatal(1, "Expected raw ADC magnitudes before the loopback mux");
    load_pattern(3);
    repeat (2) begin
      expect_sample(32'h40000000);
      expect_sample(32'h00004000);
      expect_sample(32'hc0000000);
      expect_sample(32'h0000c000);
    end
    load_pattern(4);
    repeat (16) @(negedge clk);
    expect_sample(32'h00000b6d);
    expect_sample(32'h000006db);
    expect_sample(32'h00000db6);
    expect_sample(32'h00000b6d);
    repeat (12) @(negedge clk);
    expect_sample(32'h0b6d068a);
    expect_sample(32'h06db0d14);
    expect_sample(32'h0db60a28);
    expect_sample(32'h0b6d0451);
    load_pattern(4);
    expect_sample(0);
    repeat (15) @(negedge clk);
    expect_sample(32'h00000b6d);
    $display("B210_IDENTITY_PASS");
    $finish;
  end
endmodule
