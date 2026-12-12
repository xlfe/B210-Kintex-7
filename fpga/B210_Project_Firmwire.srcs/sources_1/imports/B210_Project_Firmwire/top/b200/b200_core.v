//
// Copyright 2013 Ettus Research LLC
// Copyright 2017 Ettus Research, a National Instruments Company
//
// SPDX-License-Identifier: LGPL-3.0-or-later
//


/***********************************************************
 * B200 Core Guts
 **********************************************************/
module b200_core
#(
    parameter R0_CTRL_SID = 8'h10,
    parameter R1_CTRL_SID = 8'h20,
    parameter U0_CTRL_SID = 8'h30,
    parameter L0_CTRL_SID = 8'h40,
    parameter R0_DATA_SID = 8'h50,
    parameter R1_DATA_SID = 8'h60,
    parameter DEMUX_SID_MASK = 8'hf0,
    parameter EXTRA_BUFF_SIZE = 0,
    parameter [15:0] GPS_RX_CLKDIV = 0,
    parameter GPS_NMEA_GP_ALIAS = 0,
    parameter RADIO_FIFO_SIZE = 11,
    parameter SAMPLE_FIFO_SIZE = 11
)
(
    ////////////////////////////////////////////////////////////////////
    // bus interfaces
    ////////////////////////////////////////////////////////////////////
    input 	  bus_clk,
    input 	  bus_rst,

    input [63:0]  tx_tdata, input tx_tlast, input tx_tvalid, output tx_tready,
    output [63:0] rx_tdata, output rx_tlast, output rx_tvalid, input rx_tready,
    input [63:0]  ctrl_tdata, input ctrl_tlast, input ctrl_tvalid, output ctrl_tready,
    output [63:0] resp_tdata, output resp_tlast, output resp_tvalid, input resp_tready,

    ////////////////////////////////////////////////////////////////////
    // radio interfaces
    ////////////////////////////////////////////////////////////////////
    input 	  radio_clk,
    input 	  radio_rst,
    input spectrum_fast_clk, spectrum_fast_rst,

    input [31:0]  rx0, input [31:0] rx1,
    output [31:0] tx0, output [31:0] tx1,
    output [7:0] fe0_gpio_out, output [7:0] fe1_gpio_out,
    input [9:0] fp_gpio_in, output [9:0] fp_gpio_out, output [9:0] fp_gpio_ddr,
    input 	  pps_int, input pps_ext,

    ////////////////////////////////////////////////////////////////////
    // gpsdo uart
    ////////////////////////////////////////////////////////////////////
    input 	  rxd,
    output 	  txd,

    ////////////////////////////////////////////////////////////////////
    // core interfaces
    ////////////////////////////////////////////////////////////////////
    output [7:0]  sen, output sclk, output mosi, input miso,
    input [31:0]  rb_misc,
    output [31:0] misc_outs,
    ////////////////////////////////////////////////////////////////////
    // debug UART
    ////////////////////////////////////////////////////////////////////
    output debug_txd, input debug_rxd,
    input debug_scl, input debug_sda,

    ////////////////////////////////////////////////////////////////////
    // fe lock signals
    ////////////////////////////////////////////////////////////////////
    input [1:0] lock_signals,

    ////////////////////////////////////////////////////////////////////
    // debug signals
    ////////////////////////////////////////////////////////////////////
    output [63:0] debug,

    output pps
);
    localparam SR_CORE_SPI       = 8'd8;
    localparam SR_CORE_MISC      = 8'd16;
    localparam SR_CORE_COMPAT    = 8'd24;
    localparam SR_CORE_READBACK  = 8'd32;
    localparam SR_CORE_GPSDO_ST  = 8'd40;
    localparam SR_CORE_SYNC      = 8'd48;
    localparam SR_CORE_EXT_LEASE = 8'd56;
    localparam SR_CORE_EXT_EVENT = 8'd57;
    localparam COMPAT_MAJOR      = 16'h0010;
    localparam COMPAT_MINOR      = 16'h0000;

    reg [1:0] lock_state;
    reg [1:0] lock_state_r;

    always @(posedge bus_clk)
      if (bus_rst)
        {lock_state_r, lock_state} <= 4'h0;
      else
        {lock_state_r, lock_state} <= {lock_state, lock_signals};


    /*******************************************************************
     * PPS Timing stuff
     ******************************************************************/

    wire [1:0] pps_select, active_pps_source;
    wire [383:0] pps_health_words;
    wire [63:0] reference_period_word;
    wire reference_healthy, reference_healthy_radio;
    wire [63:0] reference_period_radio;
    b210_reference_pps reference_monitor
      (.clk(bus_clk), .rst(bus_rst), .gnss_pps(pps_int),
       .period_word(reference_period_word), .age_word(), .healthy(reference_healthy));
    b210_reference_readback reference_readback
      (.bus_clk(bus_clk), .bus_rst(bus_rst), .radio_clk(radio_clk), .radio_rst(radio_rst),
       .reference_period_word(reference_period_word), .reference_healthy(reference_healthy),
       .radio_period_word(reference_period_radio), .radio_healthy(reference_healthy_radio));
    wire auto_pps_enable;
    wire [2:0] auto_pps_status;
    b210_pps pps_logic
      (.bus_clk(bus_clk), .bus_rst(bus_rst), .requested_source(pps_select),
       .radio_clk(radio_clk), .radio_rst(radio_rst),
       .gps_pps(pps_int), .external_pps(pps_ext), .selected_pps(pps),
       .auto_enable(auto_pps_enable), .auto_status(auto_pps_status),
       .active_source(active_pps_source), .health_words(pps_health_words));

    /*******************************************************************
     * Response mux Routing logic
     ******************************************************************/
    wire [63:0] r0_resp_tdata; wire r0_resp_tlast, r0_resp_tvalid, r0_resp_tready;
    wire [63:0] r1_resp_tdata; wire r1_resp_tlast, r1_resp_tvalid, r1_resp_tready;
    wire [63:0] u0_resp_tdata; wire u0_resp_tlast, u0_resp_tvalid, u0_resp_tready;
    wire [63:0] l0_resp_tdata; wire l0_resp_tlast, l0_resp_tvalid, l0_resp_tready;

    axi_mux4 #(.WIDTH(64), .BUFFER(1)) mux_for_resp
     (.clk(bus_clk), .reset(bus_rst), .clear(1'b0),
      .i0_tdata(r0_resp_tdata), .i0_tlast(r0_resp_tlast), .i0_tvalid(r0_resp_tvalid), .i0_tready(r0_resp_tready),
      .i1_tdata(r1_resp_tdata), .i1_tlast(r1_resp_tlast), .i1_tvalid(r1_resp_tvalid), .i1_tready(r1_resp_tready),
      .i2_tdata(u0_resp_tdata), .i2_tlast(u0_resp_tlast), .i2_tvalid(u0_resp_tvalid), .i2_tready(u0_resp_tready),
      .i3_tdata(l0_resp_tdata), .i3_tlast(l0_resp_tlast), .i3_tvalid(l0_resp_tvalid), .i3_tready(l0_resp_tready),
      .o_tdata(resp_tdata), .o_tlast(resp_tlast), .o_tvalid(resp_tvalid), .o_tready(resp_tready));

    /*******************************************************************
     * Control demux Routing logic
     ******************************************************************/
    wire [63:0] r0_ctrl_tdata; wire r0_ctrl_tlast, r0_ctrl_tvalid, r0_ctrl_tready;
    wire [63:0] r1_ctrl_tdata; wire r1_ctrl_tlast, r1_ctrl_tvalid, r1_ctrl_tready;
    wire [63:0] u0_ctrl_tdata; wire u0_ctrl_tlast, u0_ctrl_tvalid, u0_ctrl_tready;
    wire [63:0] l0_ctrl_tdata; wire l0_ctrl_tlast, l0_ctrl_tvalid, l0_ctrl_tready;

    wire [63:0] ctrl_hdr;
    wire [1:0] ctrl_dst =
        ((ctrl_hdr[7:0] & DEMUX_SID_MASK) == R0_CTRL_SID)? 0 : (
        ((ctrl_hdr[7:0] & DEMUX_SID_MASK) == R1_CTRL_SID)? 1 : (
        ((ctrl_hdr[7:0] & DEMUX_SID_MASK) == U0_CTRL_SID)? 2 : (
        ((ctrl_hdr[7:0] & DEMUX_SID_MASK) == L0_CTRL_SID)? 3 : (
    3))));
    axi_demux4 #(.ACTIVE_CHAN(4'b1111), .WIDTH(64), .BUFFER(1)) demux_for_ctrl
     (.clk(bus_clk), .reset(bus_rst), .clear(1'b0),
      .header(ctrl_hdr), .dest(ctrl_dst),
      .i_tdata(ctrl_tdata), .i_tlast(ctrl_tlast), .i_tvalid(ctrl_tvalid), .i_tready(ctrl_tready),
      .o0_tdata(r0_ctrl_tdata), .o0_tlast(r0_ctrl_tlast), .o0_tvalid(r0_ctrl_tvalid), .o0_tready(r0_ctrl_tready),
      .o1_tdata(r1_ctrl_tdata), .o1_tlast(r1_ctrl_tlast), .o1_tvalid(r1_ctrl_tvalid), .o1_tready(r1_ctrl_tready),
      .o2_tdata(u0_ctrl_tdata), .o2_tlast(u0_ctrl_tlast), .o2_tvalid(u0_ctrl_tvalid), .o2_tready(u0_ctrl_tready),
      .o3_tdata(l0_ctrl_tdata), .o3_tlast(l0_ctrl_tlast), .o3_tvalid(l0_ctrl_tvalid), .o3_tready(l0_ctrl_tready));

    /*******************************************************************
     * UART
     ******************************************************************/
    wire [63:0] u0i_ctrl_tdata; wire u0i_ctrl_tlast, u0i_ctrl_tvalid, u0i_ctrl_tready;

    axi_fifo #(.WIDTH(65), .SIZE(5)) uart_timing_fifo
    (
        .clk(bus_clk), .reset(bus_rst), .clear(1'b0),
        .i_tdata({u0_ctrl_tlast, u0_ctrl_tdata}), .i_tvalid(u0_ctrl_tvalid), .i_tready(u0_ctrl_tready), .space(),
        .o_tdata({u0i_ctrl_tlast, u0i_ctrl_tdata}), .o_tvalid(u0i_ctrl_tvalid), .o_tready(u0i_ctrl_tready), .occupied()
    );

    cvita_uart #(.SIZE(7), .FIXED_RX_CLKDIV(GPS_RX_CLKDIV),
                 .NMEA_GP_ALIAS(GPS_NMEA_GP_ALIAS)) uart
    (
        .clk(bus_clk), .rst(bus_rst), .rxd(rxd), .txd(txd),
        .i_tdata(u0i_ctrl_tdata), .i_tlast(u0i_ctrl_tlast), .i_tvalid(u0i_ctrl_tvalid), .i_tready(u0i_ctrl_tready),
        .o_tdata(u0_resp_tdata), .o_tlast(u0_resp_tlast), .o_tvalid(u0_resp_tvalid), .o_tready(u0_resp_tready)
    );

    /*******************************************************************
     * Misc controls
     ******************************************************************/
    wire 	set_stb;
    wire [7:0] 	set_addr;
    wire [31:0] 	set_data;

    wire spi_ready;
    wire [31:0] spi_readback;

    wire [7:0] gpsdo_st;
    wire [7:0] radio_st;

    wire [2:0] rb_addr;
    wire ext_active, ext_valid, probe_valid, spectrum_busy, narrowband_busy;
    wire [31:0] ext_dropped;
    reg [63:0] rb_data;

    wire [63:0] l0i_ctrl_tdata; wire l0i_ctrl_tlast, l0i_ctrl_tvalid, l0i_ctrl_tready;

    wire time_sync, time_sync_r;

    axi_fifo #(.WIDTH(65), .SIZE(5)) radio_ctrl_proc_timing_fifo
    (
        .clk(bus_clk), .reset(bus_rst), .clear(1'b0),
        .i_tdata({l0_ctrl_tlast, l0_ctrl_tdata}), .i_tvalid(l0_ctrl_tvalid), .i_tready(l0_ctrl_tready), .space(),
        .o_tdata({l0i_ctrl_tlast, l0i_ctrl_tdata}), .o_tvalid(l0i_ctrl_tvalid), .o_tready(l0i_ctrl_tready), .occupied()
    );

    radio_ctrl_proc radio_ctrl_proc
     (.clk(bus_clk), .reset(bus_rst), .clear(1'b0),
      .ctrl_tdata(l0i_ctrl_tdata), .ctrl_tlast(l0i_ctrl_tlast), .ctrl_tvalid(l0i_ctrl_tvalid), .ctrl_tready(l0i_ctrl_tready),
      .resp_tdata(l0_resp_tdata), .resp_tlast(l0_resp_tlast), .resp_tvalid(l0_resp_tvalid), .resp_tready(l0_resp_tready),
      .vita_time(64'b0),
      .set_stb(set_stb), .set_addr(set_addr), .set_data(set_data),
      .ready(spi_ready), .readback(rb_data),
      .debug());

    setting_reg #(.my_addr(SR_CORE_MISC), .awidth(8), .width(32), .at_reset(8'h0)) sr_misc
     (.clk(bus_clk), .rst(bus_rst), .strobe(set_stb), .addr(set_addr), .in(set_data),
      .out(misc_outs), .changed());

    setting_reg #(.my_addr(SR_CORE_READBACK), .awidth(8), .width(3)) sr_rdback
     (.clk(bus_clk), .rst(bus_rst), .strobe(set_stb), .addr(set_addr), .in(set_data),
      .out(rb_addr), .changed());

    setting_reg #(.my_addr(SR_CORE_GPSDO_ST), .awidth(8), .width(8)) sr_gpsdo_st
     (.clk(bus_clk), .rst(GPS_RX_CLKDIV != 0 && bus_rst),
      .strobe(set_stb), .addr(set_addr), .in(set_data), .out(gpsdo_st), .changed());

    setting_reg #(.my_addr(SR_CORE_SYNC), .awidth(8), .width(3)) sr_sync
     (.clk(bus_clk), .rst(bus_rst), .strobe(set_stb), .addr(set_addr), .in(set_data),
      .out({time_sync,pps_select}), .changed());

    synchronizer time_sync_synchronizer
     (.clk(radio_clk), .rst(radio_rst), .in(time_sync), .out(time_sync_r));

    simple_spi_core #(.BASE(SR_CORE_SPI), .WIDTH(8), .CLK_IDLE(0), .SEN_IDLE(8'hFF)) misc_spi
     (.clock(bus_clk), .reset(bus_rst),
      .set_stb(set_stb), .set_addr(set_addr), .set_data(set_data),
      .readback(spi_readback), .ready(spi_ready),
      .sen(sen), .sclk(sclk), .mosi(mosi), .miso(miso),
      .debug());

    always @*
     case(rb_addr)
       3'd0 : rb_data <= { 32'hACE0BA5E, COMPAT_MAJOR, COMPAT_MINOR };
       3'd1 : rb_data <= { 32'b0, spi_readback };
       3'd2 : rb_data <= { 16'b0, radio_st, gpsdo_st, rb_misc };
       3'd3 : rb_data <= { 30'h0, lock_state_r };
       3'd4 : rb_data <= { 30'h10cc0000, probe_valid || spectrum_busy || narrowband_busy, ext_active, ext_dropped };
       default : rb_data <= 64'd0;
     endcase // case (rb_addr)

    /*******************************************************************
     * RX Data mux Routing logic
     ******************************************************************/
    wire [63:0] r0_rx_tdata; wire r0_rx_tlast, r0_rx_tvalid, r0_rx_tready;
    wire [63:0] r1_rx_tdata; wire r1_rx_tlast, r1_rx_tvalid, r1_rx_tready;
    wire [63:0] rx_tdata_int; wire rx_tlast_int, rx_tvalid_int, rx_tready_int;

   axi_mux4 #(.WIDTH(64), .BUFFER(1)) mux_for_rx
     (.clk(bus_clk), .reset(bus_rst), .clear(1'b0),
      .i0_tdata(r0_rx_tdata), .i0_tlast(r0_rx_tlast), .i0_tvalid(r0_rx_tvalid), .i0_tready(r0_rx_tready),
      .i1_tdata(r1_rx_tdata), .i1_tlast(r1_rx_tlast), .i1_tvalid(r1_rx_tvalid), .i1_tready(r1_rx_tready),
      .i2_tdata(64'b0), .i2_tlast(1'b0), .i2_tvalid(1'b0), .i2_tready(),
      .i3_tdata(64'b0), .i3_tlast(1'b0), .i3_tvalid(1'b0), .i3_tready(),
      .o_tdata(rx_tdata_int), .o_tlast(rx_tlast_int), .o_tvalid(rx_tvalid_int), .o_tready(rx_tready_int));

    wire [63:0] ext_data, merged_rx_data;
    wire ext_last, ext_ready;
    wire [63:0] probe_data, spectrum_data, narrowband_data, feature_data;
    wire narrowband_last, narrowband_valid, narrowband_ready, feature_last, feature_valid, feature_ready;
    wire [23:0] narrowband_adc;
    wire [63:0] narrowband_tick, narrowband_readback;
    wire [40:0] narrowband_write;
    wire [7:0] narrowband_slot;
    wire probe_last, probe_ready, spectrum_last, spectrum_ready, spectrum_valid;
    wire [1:0] spectrum_report_valid, spectrum_report_ready, spectrum_bin_valid, spectrum_bin_ready;
    wire [195:0] spectrum_meta;
    wire [47:0] capability_iq;
    wire [127:0] capability_tick, capability_status;
    wire [81:0] capability_write;
    wire [1:0] capability_requested;
    wire capability_lease;
    xpm_cdc_single #(.DEST_SYNC_FF(2), .SRC_INPUT_REG(1)) capability_lease_sync (
      .src_clk(bus_clk), .src_in(ext_active), .dest_clk(radio_clk), .dest_out(capability_lease));
    wire [63:0] spectrum_sequence, spectrum_report_dropped;
    wire [75:0] spectrum_mean, spectrum_peak;
    wire merged_rx_last, merged_rx_valid, merged_rx_ready;
    wire ext_lease_write = set_stb && set_addr == SR_CORE_EXT_LEASE;
    reg [63:0] ext_bus_ticks;
    always @(posedge bus_clk)
      if (bus_rst)
        ext_bus_ticks <= 0;
      else
        ext_bus_ticks <= ext_bus_ticks + 1'b1;

    b210_extension_probe #(.LEASE_CYCLES(67108864)) extension_probe
     (.clk(bus_clk), .reset(bus_rst),
      .renew(ext_lease_write && set_data == 32'h43305258),
      .stop(ext_lease_write && set_data == 0),
      .event_valid(set_stb && set_addr == SR_CORE_EXT_EVENT),
      .event_timestamp(ext_bus_ticks), .event_payload(set_data),
      .active(ext_active), .dropped(ext_dropped),
      .out_data(probe_data), .out_last(probe_last),
      .out_valid(probe_valid), .out_ready(probe_ready));

    assign spectrum_busy = feature_valid;

    wire [191:0] mixed_lane_status;
    assign narrowband_readback = 64'd0;
    assign narrowband_busy = narrowband_valid;
    capability_mixed_lane_to_c0 mixed_lanes (
      .radio_clk(radio_clk), .radio_rst(radio_rst),
      .fast_clk(spectrum_fast_clk), .fast_rst(spectrum_fast_rst),
      .bus_clk(bus_clk), .bus_rst(bus_rst),
      .lease(ext_active), .radio_lease(capability_lease),
      .iq(capability_iq[23:0]), .tick(capability_tick[63:0]),
      .settings_write(capability_write[40:0]), .settings_readback(mixed_lane_status),
      .out_data(narrowband_data), .out_last(narrowband_last),
      .out_valid(narrowband_valid), .out_ready(narrowband_ready));

    capability_spectrum_pair_to_c0 #(.ENABLE_ZOOM(1), .USER_SETTINGS(1)) feature_sources (
      .radio_clk({2{radio_clk}}), .radio_reset({2{radio_rst}}),
      .bus_clk(bus_clk), .bus_reset(bus_rst),
      .fast_clk(spectrum_fast_clk), .fast_reset(spectrum_fast_rst), .phase_step(64'd0),
      .enable(capability_requested & {2{capability_lease}}),
      .user_write({capability_write[81], capability_write[40]}),
      .user_address({capability_write[80:73], capability_write[39:32]}),
      .user_data({capability_write[72:41], capability_write[31:0]}),
      .settings_status(capability_status), .settings_pending(), .settings_rejected(),
      .config_valid(2'd0), .config_fft(4'd0), .config_zoom(4'd0),
      .config_averages(32'd0), .config_period_ticks(64'd0),
      .config_hann(2'd0), .config_wide_codes(2'd0), .config_peak(2'd0),
      .config_mean_offset_q16(52'd0), .config_peak_offset_q16(52'd0), .peak_reset_request(2'd0),
      .config_ready(), .config_error(), .active_zoom(), .epoch(),
      .sample_valid({2{!radio_rst}}), .sample_tick(capability_tick),
      .sample_i({capability_iq[47:36], capability_iq[23:12]}),
      .sample_q({capability_iq[35:24], capability_iq[11:0]}),
      .zoom_input_overflow(), .zoom_fast_overflow(),
      .ordinary_data(64'd0), .ordinary_valid(1'b0), .ordinary_last(1'b0), .ordinary_ready(),
      .narrowband_data(narrowband_data), .narrowband_valid(narrowband_valid),
      .narrowband_last(narrowband_last), .narrowband_ready(narrowband_ready),
      .out_data(feature_data), .out_valid(feature_valid), .out_last(feature_last), .out_ready(feature_ready)
    );

    b210_rx_extension_mux extension_sources
     (.clk(bus_clk), .reset(bus_rst),
      .stock_data(probe_data), .stock_last(probe_last),
      .stock_valid(probe_valid), .stock_ready(probe_ready),
      .extension_data(feature_data), .extension_last(feature_last),
      .extension_valid(feature_valid), .extension_ready(feature_ready),
      .out_data(ext_data), .out_last(ext_last),
      .out_valid(ext_valid), .out_ready(ext_ready));

    b210_rx_extension_mux extension_rx_mux
     (.clk(bus_clk), .reset(bus_rst),
      .stock_data(rx_tdata_int), .stock_last(rx_tlast_int),
      .stock_valid(rx_tvalid_int), .stock_ready(rx_tready_int),
      .extension_data(ext_data), .extension_last(ext_last),
      .extension_valid(ext_valid), .extension_ready(ext_ready),
      .out_data(merged_rx_data), .out_last(merged_rx_last),
      .out_valid(merged_rx_valid), .out_ready(merged_rx_ready));

    axi_fifo #(.WIDTH(65), .SIZE(EXTRA_BUFF_SIZE)) extra_rx_buff
     (.clk(bus_clk), .reset(bus_rst),.clear(1'b0),
      .i_tdata({merged_rx_last, merged_rx_data}), .i_tvalid(merged_rx_valid), .i_tready(merged_rx_ready),
      .o_tdata({rx_tlast, rx_tdata}), .o_tvalid(rx_tvalid), .o_tready(rx_tready));

    /*******************************************************************
     * TX Data mux Routing logic
     ******************************************************************/
    wire [63:0] r0_tx_tdata; wire r0_tx_tlast, r0_tx_tvalid, r0_tx_tready;
    wire [63:0] r1_tx_tdata; wire r1_tx_tlast, r1_tx_tvalid, r1_tx_tready;
    wire [63:0] tx_tdata_int; wire tx_tlast_int, tx_tvalid_int, tx_tready_int;

    axi_fifo #(.WIDTH(65), .SIZE(EXTRA_BUFF_SIZE)) extra_tx_buff
     (.clk(bus_clk), .reset(bus_rst),.clear(1'b0),
      .i_tdata({tx_tlast, tx_tdata}), .i_tvalid(tx_tvalid), .i_tready(tx_tready),
      .o_tdata({tx_tlast_int, tx_tdata_int}), .o_tvalid(tx_tvalid_int), .o_tready(tx_tready_int));

    wire [63:0] tx_hdr;
    wire [1:0] tx_dst =
        ((tx_hdr[7:0] & DEMUX_SID_MASK) == R0_DATA_SID)? 0 : (
        ((tx_hdr[7:0] & DEMUX_SID_MASK) == R1_DATA_SID)? 1 : (
    3));
    axi_demux4 #(.ACTIVE_CHAN(4'b0011), .WIDTH(64), .BUFFER(1)) demux_for_tx
     (.clk(bus_clk), .reset(bus_rst), .clear(1'b0),
      .header(tx_hdr), .dest(tx_dst),
      .i_tdata(tx_tdata_int), .i_tlast(tx_tlast_int), .i_tvalid(tx_tvalid_int), .i_tready(tx_tready_int),
      .o0_tdata(r0_tx_tdata), .o0_tlast(r0_tx_tlast), .o0_tvalid(r0_tx_tvalid), .o0_tready(r0_tx_tready),
      .o1_tdata(r1_tx_tdata), .o1_tlast(r1_tx_tlast), .o1_tvalid(r1_tx_tvalid), .o1_tready(r1_tx_tready),
      .o2_tdata(), .o2_tlast(), .o2_tvalid(), .o2_tready(1'b1),
      .o3_tdata(), .o3_tlast(), .o3_tvalid(), .o3_tready(1'b1));

    /*******************************************************************
     * Radio 0
     ******************************************************************/
   wire [63:0] radio0_debug;
   wire [31:0] fe0_gpio_out32;
   assign fe0_gpio_out = fe0_gpio_out32[7:0];

`ifdef B210_IMAGE_BUILD_ID
   localparam [63:0] B210_BUILD_ID = `B210_IMAGE_BUILD_ID;
`else
   localparam [63:0] B210_BUILD_ID = 64'd0;
`endif

   wire [63:0] board_dna;
   b210_board_dna board_identity (
      .clk(radio_clk), .reset(radio_rst), .readback(board_dna)
   );

   radio_legacy #(
      .RADIO_FIFO_SIZE(RADIO_FIFO_SIZE),
      .SAMPLE_FIFO_SIZE(SAMPLE_FIFO_SIZE),
      .FP_GPIO(1),
      .NEW_HB_INTERP(1),
      .NEW_HB_DECIM(1),
      .SOURCE_FLOW_CONTROL(0),
      .USER_SETTINGS(1),
      .B210_EXTENSION(1), .B210_RX_PATTERN(1), .B210_RX_CIC(1), .B210_TX_CIC(1),
      .B210_RX_CORDIC(1), .B210_RX_PRESCALE(1), .B210_RX_OUTPUT(1), .B210_TX_OUTPUT(1),
      .B210_CIC_COMPENSATION(1), .B210_WIDEBAND_RX(1),
      .B210_PPS_HEALTH(1), .B210_PPS_AUTO(1), .B210_ADC_MONITOR(1), .B210_REFERENCE_CLOCK(1), .B210_SPECTRUM(1),
      .B210_PPS_AUTO_OWNER(1), .B210_NARROWBAND(0),
      .B210_BUILD_ID(B210_BUILD_ID),
      .DEVICE("7SERIES")
   ) radio_0 (
      .board_dna(board_dna),
      .radio_clk(radio_clk), .radio_rst(radio_rst),
      .rx(rx0), .tx(tx0), .pps(pps), .time_sync(time_sync_r),
      .narrowband_iq(narrowband_adc), .narrowband_tick(narrowband_tick),
      .narrowband_write(narrowband_write), .narrowband_slot(narrowband_slot),
      .narrowband_readback(narrowband_readback),
      .spectrum_lease(ext_active),
      .capability_iq(capability_iq[0 +: 24]),
      .capability_tick(capability_tick[0 +: 64]),
      .capability_write(capability_write[0 +: 41]),
      .capability_requested(capability_requested[0]),
      .capability_status(capability_status[0 +: 64]),
      .mixed_lane_status(mixed_lane_status),
      .spectrum_report_valid(spectrum_report_valid[0]), .spectrum_report_ready(spectrum_report_ready[0]),
      .spectrum_meta(spectrum_meta[97:0]), .spectrum_sequence(spectrum_sequence[31:0]),
      .spectrum_report_dropped(spectrum_report_dropped[31:0]),
      .spectrum_bin_valid(spectrum_bin_valid[0]), .spectrum_bin_ready(spectrum_bin_ready[0]),
      .spectrum_mean(spectrum_mean[37:0]), .spectrum_peak(spectrum_peak[37:0]),
      .pps_active_source(active_pps_source), .pps_health_words(pps_health_words),
      .reference_period_word(reference_period_radio), .reference_healthy(reference_healthy_radio),
      .pps_auto_status(auto_pps_status), .pps_auto_request(auto_pps_enable),
      .fe_gpio_in(32'h00000000), .fe_gpio_out(fe0_gpio_out32), .fe_gpio_ddr(/* Always assumed to be outputs */),
      .fp_gpio_in(fp_gpio_in), .fp_gpio_out(fp_gpio_out), .fp_gpio_ddr(fp_gpio_ddr),
      .bus_clk(bus_clk), .bus_rst(bus_rst),
      .tx_tdata(r0_tx_tdata), .tx_tlast(r0_tx_tlast), .tx_tvalid(r0_tx_tvalid), .tx_tready(r0_tx_tready),
      .rx_tdata(r0_rx_tdata), .rx_tlast(r0_rx_tlast),  .rx_tvalid(r0_rx_tvalid), .rx_tready(r0_rx_tready),
      .ctrl_tdata(r0_ctrl_tdata), .ctrl_tlast(r0_ctrl_tlast),  .ctrl_tvalid(r0_ctrl_tvalid), .ctrl_tready(r0_ctrl_tready),
      .resp_tdata(r0_resp_tdata), .resp_tlast(r0_resp_tlast),  .resp_tvalid(r0_resp_tvalid), .resp_tready(r0_resp_tready),
      .debug(radio0_debug)
   );

    /*******************************************************************
     * Radio 1
     ******************************************************************/
`ifdef TARGET_B210 // B210 Has two radio instances.
   assign      radio_st = 8'h2;

   wire [63:0] radio1_debug;
   wire [31:0] fe1_gpio_out32;
   assign fe1_gpio_out = fe1_gpio_out32[7:0];

   radio_legacy #(
      .RADIO_FIFO_SIZE(RADIO_FIFO_SIZE),
      .SAMPLE_FIFO_SIZE(SAMPLE_FIFO_SIZE),
      .FP_GPIO(0),
      .NEW_HB_INTERP(1),
      .NEW_HB_DECIM(1),
      .SOURCE_FLOW_CONTROL(0),
      .USER_SETTINGS(1),
      .B210_EXTENSION(1), .B210_RX_PATTERN(1), .B210_RX_CIC(1), .B210_TX_CIC(1),
      .B210_RX_CORDIC(1), .B210_RX_PRESCALE(1), .B210_RX_OUTPUT(1), .B210_TX_OUTPUT(1),
      .B210_CIC_COMPENSATION(1), .B210_WIDEBAND_RX(1),
      .B210_PPS_HEALTH(1), .B210_PPS_AUTO(1), .B210_ADC_MONITOR(1), .B210_REFERENCE_CLOCK(1), .B210_SPECTRUM(1),
      .B210_BUILD_ID(B210_BUILD_ID),
      .DEVICE("7SERIES")
   ) radio_1 (
      .board_dna(board_dna),
      .radio_clk(radio_clk), .radio_rst(radio_rst),
      .rx(rx1), .tx(tx1), .pps(pps), .time_sync(time_sync_r),
      .spectrum_lease(ext_active),
      .capability_iq(capability_iq[24 +: 24]),
      .capability_tick(capability_tick[64 +: 64]),
      .capability_write(capability_write[41 +: 41]),
      .capability_requested(capability_requested[1]),
      .capability_status(capability_status[64 +: 64]),
      .mixed_lane_status(192'd0),
      .spectrum_report_valid(spectrum_report_valid[1]), .spectrum_report_ready(spectrum_report_ready[1]),
      .spectrum_meta(spectrum_meta[195:98]), .spectrum_sequence(spectrum_sequence[63:32]),
      .spectrum_report_dropped(spectrum_report_dropped[63:32]),
      .spectrum_bin_valid(spectrum_bin_valid[1]), .spectrum_bin_ready(spectrum_bin_ready[1]),
      .spectrum_mean(spectrum_mean[75:38]), .spectrum_peak(spectrum_peak[75:38]),
      .pps_active_source(active_pps_source), .pps_health_words(pps_health_words),
      .reference_period_word(reference_period_radio), .reference_healthy(reference_healthy_radio),
      .fe_gpio_in(32'h00000000), .fe_gpio_out(fe1_gpio_out32), .fe_gpio_ddr(/* Always assumed to be outputs */),
      .fp_gpio_in(32'h00000000), .fp_gpio_out(), .fp_gpio_ddr(),
      .bus_clk(bus_clk), .bus_rst(bus_rst),
      .tx_tdata(r1_tx_tdata), .tx_tlast(r1_tx_tlast), .tx_tvalid(r1_tx_tvalid), .tx_tready(r1_tx_tready),
      .rx_tdata(r1_rx_tdata), .rx_tlast(r1_rx_tlast),  .rx_tvalid(r1_rx_tvalid), .rx_tready(r1_rx_tready),
      .ctrl_tdata(r1_ctrl_tdata), .ctrl_tlast(r1_ctrl_tlast),  .ctrl_tvalid(r1_ctrl_tvalid), .ctrl_tready(r1_ctrl_tready),
      .resp_tdata(r1_resp_tdata), .resp_tlast(r1_resp_tlast),  .resp_tvalid(r1_resp_tvalid), .resp_tready(r1_resp_tready),
      .pps_auto_status(auto_pps_status), .pps_auto_request(),
      .debug(radio1_debug)
   );
`else
    assign radio_st = 8'h1;
    assign {capability_iq[47:24], capability_tick[127:64], capability_write[81:41],
            capability_requested[1]} = 0;
    assign {spectrum_report_valid[1], spectrum_meta[195:98], spectrum_sequence[63:32],
            spectrum_report_dropped[63:32], spectrum_bin_valid[1],
            spectrum_mean[75:38], spectrum_peak[75:38]} = 0;

    //assign undriven outputs
    assign fe1_gpio_out = 32'b0; //Always assumed to be outputs
    assign tx1 = 32'b0;

    //unused control signals -- leave in loopback
    assign r1_resp_tdata = r1_ctrl_tdata;
    assign r1_resp_tlast = r1_ctrl_tlast;
    assign r1_resp_tvalid = r1_ctrl_tvalid;
    assign r1_ctrl_tready = r1_resp_tready;

    //unused data signals -- leave in loopback
    assign r1_rx_tdata = r1_tx_tdata;
    assign r1_rx_tlast = r1_tx_tlast;
    assign r1_rx_tvalid = r1_tx_tvalid;
    assign r1_tx_tready = r1_tx_tready;

`endif // !`ifdef TARGET_B210

   /*******************************************************************
    * Debug UART for FX3
    ******************************************************************/

   wire        debug_stb;
   wire [31:0] debug_data;
   wire [7:0]  debug_addr;
   wire [31:0] debug_serial;


   serial_to_settings serial_to_settings_i1
     (
      .clk(bus_clk),
      .reset(bus_rst),
      .scl(debug_scl),
      .sda(debug_sda),
      .set_stb(debug_stb),
      .set_addr(debug_addr),
      .set_data(debug_data),
      .debug(debug_serial)
      );

   // Nasty Hack to convert settings to wishbone crudely.
   reg    wb_stb;
   wire   wb_ack_o;

   always @(posedge bus_clk)
     wb_stb <= debug_stb ? 1 : ((wb_ack_o) ? 0 : wb_stb);

   simple_uart debug_uart
   (
      .clk_i(bus_clk),
      .rst_i(bus_rst),
      .we_i(wb_stb),
      .stb_i(wb_stb),
      .cyc_i(wb_stb),
      .ack_o(wb_ack_o),
      .adr_i(debug_addr[2:0]),
      .dat_i(debug_data[31:0]),
      .dat_o(),
      .rx_int_o(),
      .tx_int_o(),
      .tx_o(debug_txd),
      .rx_i(debug_rxd),
      .baud_o()
   );

endmodule // b200_core

// SPDX-License-Identifier: LGPL-3.0-or-later
module b210_board_dna (
    input wire clk,
    input wire reset,
    output wire [63:0] readback
);
    localparam [5:0] LOAD = 6'd0, DONE = 6'd58;
    reg [5:0] step;
    reg [56:0] dna;
    wire dout;

    DNA_PORT identity (
        .CLK(clk), .DIN(1'b0), .DOUT(dout),
        .READ(!reset && step == LOAD),
        .SHIFT(!reset && step != LOAD && step != DONE)
    );

    always @(posedge clk) begin
        if (reset) begin
            step <= LOAD;
            dna <= 57'd0;
        end else if (step != DONE) begin
            step <= step + 1'b1;
            if (step != LOAD)
                dna <= {dna[55:0], dout};
        end
    end

    assign readback = step == DONE ? {7'h56, dna} : 64'd0;
endmodule
