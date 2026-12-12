`timescale 1ns/1ps

// Minimal behaviour of the command-side SRL used by the vendor AXI FIFO.
module SRLC32E #(parameter [31:0] INIT = 0) (
  input [4:0] A, input CE, CLK, D, output Q, Q31
);
  reg [31:0] values = INIT;
  always @(posedge CLK)
    if (CE) values <= {values[30:0], D};
  assign Q = values[A];
  assign Q31 = values[31];
endmodule

module b210_gnss_tb #(parameter GPS_NMEA_GP_ALIAS = 0);
  reg clk = 0, rst = 1, pin_rx = 1;
  always #5 clk = ~clk;
  wire uart_rx;
  synchronizer #(.INITIAL_VAL(1'b1)) input_sync
    (.clk(clk), .rst(rst), .in(pin_rx), .out(uart_rx));

  b200_core #(.GPS_RX_CLKDIV(16'd2604), .GPS_NMEA_GP_ALIAS(GPS_NMEA_GP_ALIAS)) core
    (.bus_clk(clk), .bus_rst(rst), .rxd(uart_rx));

  reg ctrl_valid = 0, ctrl_last = 0, setting_strobe = 0;
  reg [63:0] ctrl_data = 0;
  reg [7:0] setting_addr = 0;
  reg [31:0] setting_data = 0;
  reg reply_ready = 1;
  integer beat = 0, byte_count = 0;
  localparam realtime BIT_PERIOD = 1e9 / 38400.0;

  always @(posedge clk)
    if (!rst && core.u0_resp_tvalid && reply_ready) begin
      case (beat)
        0: if (core.u0_resp_tlast !== 0 ||
               core.u0_resp_tdata !== {4'ha, byte_count[11:0], 16'd24, 32'h00300000})
             $fatal(1, "Invalid UART response header");
        1: if (core.u0_resp_tlast !== 0 || core.u0_resp_tdata !== 0)
             $fatal(1, "Invalid UART timestamp");
        2: begin
          if (core.u0_resp_tlast !== 1 || core.u0_resp_tdata[63:8] !== 0)
            $fatal(1, "Invalid UART response body");
          $display("UART_BYTE %02x", core.u0_resp_tdata[7:0]);
          byte_count = byte_count + 1;
        end
      endcase
      beat = (beat + 1) % 3;
    end

  task serial_byte(input byte data);
    pin_rx = 0;
    #BIT_PERIOD;
    for (integer bit_index = 0; bit_index < 8; bit_index = bit_index + 1) begin
      pin_rx = data[bit_index];
      #BIT_PERIOD;
    end
    pin_rx = 1;
    #BIT_PERIOD;
  endtask

  task serial_line(input string sentence);
    for (integer index = 0; index < sentence.len(); index = index + 1)
      serial_byte(sentence[index]);
  endtask

  task send_beat(input [63:0] word, input bit last);
    @(negedge clk);
    ctrl_data = word;
    ctrl_last = last;
    ctrl_valid = 1;
    @(posedge clk);
    while (!core.u0_ctrl_tready) @(posedge clk);
    @(negedge clk);
    ctrl_valid = 0;
  endtask

  task send_uart_command(input [15:0] baud_div, input [7:0] data);
    send_beat(64'h8000001000000030, 0);
    send_beat({16'd0, baud_div, 24'd0, data}, 1);
  endtask

  task write_setting(input [7:0] address, input [31:0] data);
    @(negedge clk);
    setting_strobe = 1;
    setting_addr = address;
    setting_data = data;
    @(negedge clk);
    setting_strobe = 0;
  endtask

  task check_status(input [7:0] expected);
    write_setting(32, 2);
    #1;
    if (core.rb_data[39:32] !== expected)
      $fatal(1, "GPSDO status %h, expected %h", core.rb_data[39:32], expected);
  endtask

  initial begin
    force core.u0_ctrl_tdata = ctrl_data;
    force core.u0_ctrl_tlast = ctrl_last;
    force core.u0_ctrl_tvalid = ctrl_valid;
    force core.u0_resp_tready = reply_ready;
    force core.set_stb = setting_strobe;
    force core.set_addr = setting_addr;
    force core.set_data = setting_data;
    repeat (10) @(negedge clk);
    rst = 0;
    check_status(0);
    write_setting(40, 32'h83);
    check_status(8'h83);
    rst = 1;
    repeat (10) @(negedge clk);
    rst = 0;
    check_status(0);

    // No upstream packets before UHD supplies its UART SID.
    serial_byte("X");
    if (byte_count != 0) $fatal(1, "UART transmitted before stream setup");

    // The first host request sets its normal 115,200-baud divider.
    send_uart_command(16'd868, "*");
    send_uart_command(16'd868, "I");
    send_uart_command(16'd868, "D");
    send_uart_command(16'd868, "N");
    send_uart_command(16'd868, "?");
    send_uart_command(16'd868, 8'h0d);
    send_uart_command(16'd868, 8'h0a);
    #1000;
    reply_ready = 0;
    // A short transport stall overlaps the first several GNSS bytes.
    fork
      serial_line("$GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*47\015\n");
      begin
        #900000;
        @(negedge clk);
        reply_ready = 1;
      end
    join
    // A second host command changes the TX divider during this session.
    // The GNSS RX divider must stay fixed and the talker ID intact.
    send_uart_command(16'd1736, "?");
    #1000;
    serial_line("$GNGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*59\015\n");
    #100000;
    if (beat != 0) $fatal(1, "Incomplete GNSS response");
    $display("B210_GNSS_PASS");
    $finish;
  end
endmodule
