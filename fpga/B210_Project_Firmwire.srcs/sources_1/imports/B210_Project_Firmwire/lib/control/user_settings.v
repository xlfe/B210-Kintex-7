//
// Copyright 2012 Ettus Research LLC
// Copyright 2018 Ettus Research, a National Instruments Company
//
// SPDX-License-Identifier: LGPL-3.0-or-later
//
// This program is free software: you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation, either version 3 of the License, or
// (at your option) any later version.
//
// This program is distributed in the hope that it will be useful,
// but WITHOUT ANY WARRANTY; without even the implied warranty of
// MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
// GNU General Public License for more details.
//
// You should have received a copy of the GNU General Public License
// along with this program.  If not, see <http://www.gnu.org/licenses/>.
//

// User settings bus
//
// Provides 8-bit address, 32-bit data write only bus for user settings, consumes to addresses in
// normal settings bus.
//
// Write user address to BASE
// Write user data to BASE+1
//
// The user_set_stb will strobe after data write, must write new address even if same as previous one.

module user_settings
  #(parameter BASE=0)
  (input clk,
   input rst,

   input         set_stb,
   input [7:0]   set_addr,
   input [31:0]  set_data,

   output        set_stb_user,
   output [7:0]  set_addr_user,
   output [31:0] set_data_user
   );

   wire 	 addr_changed, data_changed;
   reg 		 stb_int;
   
   setting_reg #(.my_addr(BASE+0),.width(8)) sr_0
     (.clk(clk),.rst(rst),.strobe(set_stb),.addr(set_addr),
      .in(set_data),.out(set_addr_user),.changed(addr_changed) );
   
   setting_reg #(.my_addr(BASE+1)) sr_1
     (.clk(clk),.rst(rst),.strobe(set_stb),.addr(set_addr),
      .in(set_data),.out(set_data_user),.changed(data_changed) );
   
   always @(posedge clk)
     if (rst|set_stb_user)
       stb_int <= 0;
     else
       if (addr_changed)
         stb_int <= 1;
   
   assign set_stb_user = stb_int & data_changed;
   
endmodule // user_settings

// Read-only identity slots for the B210 Kintex-7 extension.
// SPDX-License-Identifier: LGPL-3.0-or-later
module b210_extension_readback #(
    parameter [63:0] BUILD_ID = 64'd0,
    parameter RX_PATTERN = 0,
    parameter RX_CIC = 0,
    parameter TX_CIC = 0,
    parameter RX_CORDIC = 0,
    parameter RX_PRESCALE = 0,
    parameter RX_OUTPUT = 0,
    parameter TX_OUTPUT = 0,
    parameter CIC_COMPENSATION = 0,
    parameter WIDEBAND_RX = 0,
    parameter PPS_HEALTH = 0,
    parameter PPS_AUTO = 0,
    parameter ADC_MONITOR = 0,
    parameter REFERENCE_CLOCK = 0,
    parameter SPECTRUM = 0,
    parameter NARROWBAND = 0
) (
    input [7:0] slot,
    output reg [63:0] value
);
    always @*
      case (slot)
        8'd1: value = {32'h4232314b, 16'd1, (NARROWBAND ? 16'd15 : SPECTRUM ? 16'd14 : WIDEBAND_RX ? 16'd13 :
            CIC_COMPENSATION ? 16'd12 : TX_OUTPUT ? 16'd11 : RX_OUTPUT ? 16'd10 :
            RX_PRESCALE ? 16'd9 : REFERENCE_CLOCK ? 16'd8 : RX_CORDIC ? 16'd7 :
            TX_CIC ? 16'd6 : RX_CIC ? 16'd5 : ADC_MONITOR ? 16'd4 : PPS_AUTO ? 16'd3 :
            PPS_HEALTH ? 16'd2 : RX_PATTERN ? 16'd1 : 16'd0)}; // ABI 1.x
        8'd2: value = {48'd0, NARROWBAND != 0, SPECTRUM != 0, WIDEBAND_RX != 0, CIC_COMPENSATION != 0, TX_OUTPUT != 0,
            RX_OUTPUT != 0, RX_PRESCALE != 0, REFERENCE_CLOCK != 0, RX_CORDIC != 0,
            TX_CIC != 0, RX_CIC != 0, ADC_MONITOR != 0, PPS_AUTO != 0, PPS_HEALTH != 0,
            RX_PATTERN != 0, 1'b1}; // Capability bitmap
        8'd3: value = BUILD_ID;
        default: value = 0;
      endcase
endmodule

// Runs on the DDC input clock. An accepted mode write restarts the sequence.
// SPDX-License-Identifier: LGPL-3.0-or-later
module b210_rx_pattern (
    input clk,
    input rst,
    input configure,
    input [31:0] command,
    input [31:0] samples_in,
    output reg [31:0] samples_out,
    output reg [2:0] mode
);
    reg [31:0] sequence_state;
    initial mode = 0;

    always @(posedge clk) begin
      if (rst) begin
        mode <= 0;
        sequence_state <= 1;
      end else if (configure && command <= 4) begin
        mode <= command[2:0];
        sequence_state <= 1;
      end else begin
        case (mode)
          2: sequence_state <= 0;
          3: sequence_state[1:0] <= sequence_state[1:0] + 2'd1;
          4: sequence_state <= {sequence_state[30:0],
            sequence_state[31] ^ sequence_state[21] ^ sequence_state[1] ^ sequence_state[0]};
          default: sequence_state <= 1;
        endcase
      end
    end

    always @* begin
      case (mode)
        1: samples_out = 32'h4000_e000; // I = +1/2, Q = -1/4 full scale
        2: samples_out = sequence_state[0] ? 32'h4000_0000 : 32'd0;
        3: case (sequence_state[1:0])
             1: samples_out = 32'h4000_0000;
             2: samples_out = 32'h0000_4000;
             3: samples_out = 32'hc000_0000;
             0: samples_out = 32'h0000_c000;
           endcase
        4: samples_out = {4'd0, sequence_state[31:20], 4'd0, sequence_state[15:4]};
        default: samples_out = samples_in;
      endcase
    end
endmodule
