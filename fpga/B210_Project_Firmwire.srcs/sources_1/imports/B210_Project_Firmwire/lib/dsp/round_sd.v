//
// Copyright 2021 Ettus Research, a National Instruments Brand
//
// SPDX-License-Identifier: LGPL-3.0-or-later
//

module round_sd #(
  parameter WIDTH_IN   = 18,
  parameter WIDTH_OUT  = 16,
  parameter DISABLE_SD = 0,
  parameter ENABLE_RNE = 0
) (
  input                      clk,
  input                      reset,
  input      [ WIDTH_IN-1:0] in,
  input                      strobe_in,
  input                      rne_enable,
  output reg [WIDTH_OUT-1:0] out         = 0,
  output reg                 strobe_out  = 0
);

  localparam ERR_WIDTH = WIDTH_IN - WIDTH_OUT + 1;

  wire [ERR_WIDTH-1:0] err;
  wire [WIDTH_IN-1:0]  err_ext, err_ext_01, sum;
  wire [WIDTH_OUT-1:0] out_pre;
  wire                 strobe_pre, epoch_reset;
  wire [ERR_WIDTH-1:0] vendor_err;
  wire [WIDTH_OUT-1:0] vendor_out;

  sign_extend #(
    .bits_in  (ERR_WIDTH),
    .bits_out (WIDTH_IN)
  ) ext_err (
    .in  (err),
    .out (err_ext)
  );

  assign err_ext_01 =
    //synthesis translate_off
    // Disallow X from getting stuck on the err_ext feedback path in simulation
    (^err_ext === 1'bX) ? 0 :
    //synthesis translate_on
    err_ext;

  add2_and_clip_reg #(
    .WIDTH (WIDTH_IN)
  ) add2_and_clip_reg (
    .clk        (clk),
    .rst        (epoch_reset),
    .in1        (in),
    .in2        ((DISABLE_SD == 0) ? err_ext_01 : {WIDTH_IN{1'b0}}),
    .strobe_in  (strobe_in),
    .sum        (sum),
    .strobe_out (strobe_pre)
  );

  round #(
    .bits_in  (WIDTH_IN),
    .bits_out (WIDTH_OUT)
  ) round_sum (
    .in  (sum),
    .out (vendor_out),
    .err (vendor_err)
  );

  generate
    if (ENABLE_RNE) begin : gen_rne
      localparam [4:0] SHIFT = WIDTH_IN - WIDTH_OUT;
      wire [WIDTH_OUT-1:0] rne_out;
      wire [WIDTH_IN-1:0] rne_error = sum - {rne_out, {(WIDTH_IN-WIDTH_OUT){1'b0}}};
      reg previous_mode = 0;

      // Changing the rounding rule starts a fresh feedback epoch.
      // The register interface only permits this while RX is stopped.
      always @(posedge clk)
        previous_mode <= rne_enable;
      assign epoch_reset = reset || previous_mode != rne_enable;

      cic_round_saturate #(.bw(WIDTH_OUT), .maxbitgain(WIDTH_IN-WIDTH_OUT)) round_even
        (.shift(SHIFT), .signal_in(sum), .saturated(rne_out));
      assign out_pre = rne_enable ? rne_out : vendor_out;
      assign err = rne_enable ? rne_error[ERR_WIDTH-1:0] : vendor_err;
    end else begin : gen_vendor
      assign epoch_reset = reset;
      assign out_pre = vendor_out;
      assign err = vendor_err;
    end
  endgenerate

  always @(posedge clk) begin
    if (epoch_reset) begin
      strobe_out <= 1'b0;
    end else begin
      strobe_out <= strobe_pre;
      if (strobe_pre) begin
        out <= out_pre;
      end
    end
  end

endmodule // round_sd
