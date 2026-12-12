// SPDX-License-Identifier: LGPL-3.0-or-later
// Cross each stable clock-status level independently. Combine them only
// after synchronisation, and drive the fast-domain reset from a register.
module capability_spectrum_fast_reset (
    input wire clk,
    input wire clocks_ready,
    input wire spectrum_locked,
    output reg reset = 1'b1
);
    wire bus_reset, lock_reset;
    synchronizer #(.STAGES(10), .INITIAL_VAL(1), .FALSE_PATH_TO_IN(1)) bus_ready_sync (
        .clk(clk), .rst(1'b0), .in(!clocks_ready), .out(bus_reset)
    );
    synchronizer #(.STAGES(10), .INITIAL_VAL(1), .FALSE_PATH_TO_IN(1)) spectrum_lock_sync (
        .clk(clk), .rst(1'b0), .in(!spectrum_locked), .out(lock_reset)
    );

    always @(posedge clk)
        reset <= bus_reset | lock_reset;
endmodule
