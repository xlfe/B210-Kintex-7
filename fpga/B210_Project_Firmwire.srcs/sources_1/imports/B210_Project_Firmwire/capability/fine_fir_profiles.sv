// SPDX-License-Identifier: LGPL-3.0-or-later
module capability_fine_fir_profiles #(
    parameter ROM_FILE = "fine_fir_profiles.mem"
)(
    input wire [3:0] profile,
    input wire [4:0] pair_index,
    output wire signed [17:0] coefficient,
    output wire profile_valid
);
    reg signed [17:0] taps [0:63];
    initial $readmemh(ROM_FILE, taps);

    assign profile_valid = profile < 2;
    assign coefficient = profile_valid ? taps[{profile[0], pair_index}] : 18'sd0;
endmodule
