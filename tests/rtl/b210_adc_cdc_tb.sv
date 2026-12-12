`timescale 1ns/1ps

module b210_adc_cdc_case #(
  parameter CASE_ID = 0, BUS_HALF_NS = 5, RADIO_HALF_NS = 7
)(output reg done = 0);
  reg bus_clk = 0, radio_clk = 0, rst = 1;
  always #(BUS_HALF_NS) bus_clk = ~bus_clk;
  initial begin
    #1.5;
    forever #(RADIO_HALF_NS) radio_clk = ~radio_clk;
  end

  reg [63:0] bus_command = 0;
  reg bus_valid = 0, bus_last = 0;
  wire bus_ready;
  wire [63:0] radio_command, radio_reply, bus_reply;
  wire command_valid, command_last, command_ready;
  wire reply_valid, reply_last, reply_ready, bus_reply_valid, bus_reply_last;
  axi_fifo_2clk #(.WIDTH(65), .SIZE(0)) commands (
    .reset(rst), .i_aclk(bus_clk), .i_tdata({bus_last, bus_command}),
    .i_tvalid(bus_valid), .i_tready(bus_ready), .o_aclk(radio_clk),
    .o_tdata({command_last, radio_command}), .o_tvalid(command_valid), .o_tready(command_ready)
  );
  axi_fifo_2clk #(.WIDTH(65), .SIZE(0)) responses (
    .reset(rst), .i_aclk(radio_clk), .i_tdata({reply_last, radio_reply}),
    .i_tvalid(reply_valid), .i_tready(reply_ready), .o_aclk(bus_clk),
    .o_tdata({bus_reply_last, bus_reply}), .o_tvalid(bus_reply_valid), .o_tready(1'b1)
  );

  wire set_stb, user_stb;
  wire [7:0] set_addr, user_addr, read_slot;
  wire [31:0] set_data, user_data;
  wire [63:0] status, clips, peaks;
  reg [63:0] readback;
  always @* begin
    case (read_slot)
      13: readback = status;
      14: readback = clips;
      15: readback = peaks;
      default: readback = 0;
    endcase
  end

  radio_ctrl_proc processor (
    .clk(radio_clk), .reset(rst), .clear(1'b0),
    .ctrl_tdata(radio_command), .ctrl_tlast(command_last),
    .ctrl_tvalid(command_valid), .ctrl_tready(command_ready),
    .resp_tdata(radio_reply), .resp_tlast(reply_last),
    .resp_tvalid(reply_valid), .resp_tready(reply_ready), .vita_time(64'd0),
    .set_stb(set_stb), .set_addr(set_addr), .set_data(set_data),
    .ready(1'b1), .readback(readback), .debug()
  );
  user_settings #(.BASE(253)) settings_decoder (
    .clk(radio_clk), .rst(rst), .set_stb(set_stb), .set_addr(set_addr),
    .set_data(set_data), .set_stb_user(user_stb),
    .set_addr_user(user_addr), .set_data_user(user_data)
  );
  setting_reg #(.my_addr(255), .width(8)) select_reply (
    .clk(radio_clk), .rst(rst), .strobe(set_stb), .addr(set_addr),
    .in(set_data), .out(read_slot), .changed()
  );
  b210_adc_monitor monitor (
    .clk(radio_clk), .rst(rst), .sample_i(12'h800), .sample_q(12'h7ff),
    .configure(user_stb && user_addr == 26), .command(user_data),
    .status(status), .clips(clips), .peaks(peaks)
  );

  task send_beat(input [63:0] value, input bit last);
    @(negedge bus_clk);
    bus_command = value;
    bus_last = last;
    bus_valid = 1;
    @(posedge bus_clk);
    while (!bus_ready) @(posedge bus_clk);
    @(negedge bus_clk);
    bus_valid = 0;
  endtask

  reg [63:0] reply;
  task write_register(input [7:0] address, input [31:0] value);
    send_beat(64'h8000001000040050, 0);
    send_beat({24'd0, address, value}, 1);
    @(posedge bus_clk);
    while (!(bus_reply_valid && bus_reply_last)) @(posedge bus_clk);
    reply = bus_reply;
    @(negedge bus_clk);
  endtask

  task adc_command(input [31:0] value);
    write_register(253, 26);
    write_register(254, value);
  endtask

  task read_register(input [7:0] slot);
    write_register(255, slot);
    write_register(32, 7);
  endtask

  reg [31:0] count;
  initial begin
    #500;
    rst = 0;
    #500;
    adc_command(3);
    read_register(13);
    if (reply !== 64'h100000002) $fatal(1, "Reset did not leave monitor inactive");
    adc_command(1);
    repeat (20) @(negedge radio_clk);
    adc_command(0);
    adc_command(3);
    read_register(13);
    if (reply !== 64'h20000000e) $fatal(1, "Invalid ADC snapshot status");
    read_register(15);
    count = reply[63:32];
    if (count < 20 || reply[23:0] !== 24'h7ff800) $fatal(1, "Invalid raw peak readback");
    read_register(14);
    if (reply !== {count, count}) $fatal(1, "Cross-domain rail counts disagree");
    adc_command(2);
    read_register(13);
    if (reply[1:0] !== 0) $fatal(1, "Clear did not invalidate the snapshot");
    adc_command(3);
    read_register(14);
    if (reply !== 0) $fatal(1, "Clear did not remove rail counts");
    read_register(15);
    if (reply !== 0) $fatal(1, "Clear did not remove peaks and sample count");
    $display("ADC_CDC_PASS case=%0d captured=%0d", CASE_ID, count);
    done = 1;
  end
endmodule

module b210_adc_cdc_tb;
  wire done_0, done_1;
  b210_adc_cdc_case case_0(done_0);
  b210_adc_cdc_case #(.CASE_ID(1), .BUS_HALF_NS(7), .RADIO_HALF_NS(5))
      case_1(done_1);
  initial begin
    wait (done_0 && done_1);
    $finish;
  end
  initial begin
    #30000;
    $fatal(1, "ADC control CDC simulation timed out");
  end
endmodule
