// SPDX-License-Identifier: LGPL-3.0-or-later
// Join bank results before aperture ordering. Input records carry global
// lane IDs and a timestamp at bits 199:136, as in the window event format.
module capability_fir_bank_merge #(
    parameter BANKS = 2,
    parameter BANK_BITS = BANKS > 1 ? $clog2(BANKS) : 1
)(
    input wire clk, reset,
    input wire [BANKS-1:0] active, frontier_valid, bank_valid, bank_stale,
    input wire [BANKS-1:0][63:0] frontier,
    input wire [BANKS-1:0][204:0] bank_record,
    output reg [BANKS-1:0] bank_ready,
    output wire safe_valid,
    output reg [63:0] safe_tick,
    output wire result_valid,
    input wire result_ready,
    output reg [204:0] result_payload
);
    reg occupied;
    reg [BANK_BITS-1:0] priority_bank, grant;
    reg granted, found;
    integer index;
    wire can_take = !occupied || result_ready;

    assign safe_valid = !reset && (|active) && (&(frontier_valid | ~active));
    assign result_valid = !reset && occupied;

    function automatic earlier(input [63:0] a, b);
        return $signed(a - b) < 0;
    endfunction

    always @* begin
        granted = 0;
        grant = 0;
        bank_ready = 0;
        index = 0;
        if (!reset) begin
            // Stale results never occupy the shared output slot.
            bank_ready = bank_stale | ~active;
            for (int offset = 0; offset < BANKS; offset++) begin
                index = int'(priority_bank) + offset;
                if (index >= BANKS) index = index - BANKS;
                if (!granted && can_take && active[index] && bank_valid[index] && !bank_stale[index]) begin
                    grant = BANK_BITS'(index);
                    granted = 1;
                    bank_ready[index] = 1;
                end
            end
        end
    end

    always @* begin
        found = occupied;
        safe_tick = occupied ? result_payload[199:136] : 0;
        for (int bank = 0; bank < BANKS; bank++) if (active[bank]) begin
            if (!found || earlier(frontier[bank], safe_tick)) safe_tick = frontier[bank];
            found = 1;
        end
    end

    always @(posedge clk) begin
        if (reset) begin
            occupied <= 0;
            priority_bank <= 0;
        end else if (can_take) begin
            occupied <= granted;
            if (granted) begin
                result_payload <= bank_record[grant];
                priority_bank <= grant == BANKS - 1 ? 0 : grant + 1'b1;
            end
        end
    end
endmodule
