// A close marker follows all old data on every receiver queue. The bus
// does not reopen until it has consumed all markers, even after a brief
// lease pulse or when no receiver is configured.
module b210_narrowband_lease (
  input wire bus_clk,
  input wire bus_reset,
  input wire lease,
  input wire [7:0] barriers_drained,
  output wire bus_enabled,
  output wire closing,
  input wire radio_clk,
  output wire radio_reset,
  output wire radio_enabled,
  input wire [7:0] seal_ready,
  output wire [7:0] seal
);
  localparam CLOSED = 2'd0, OPENING = 2'd1, OPEN = 2'd2, CLOSING = 2'd3;
  reg [1:0] state;
  reg stop_pending;
  reg [7:0] drained;
  wire request_open = state == OPENING || state == OPEN;
  wire seen_open;
  reg was_open;
  reg [7:0] seal_pending;

  xpm_cdc_async_rst #(.DEST_SYNC_FF(4)) reset_sync (
    .src_arst(bus_reset), .dest_clk(radio_clk), .dest_arst(radio_reset)
  );
  xpm_cdc_single #(.DEST_SYNC_FF(2), .SRC_INPUT_REG(1)) open_sync (
    .src_clk(bus_clk), .src_in(request_open), .dest_clk(radio_clk), .dest_out(radio_enabled)
  );
  xpm_cdc_single #(.DEST_SYNC_FF(2), .SRC_INPUT_REG(1)) acknowledge_sync (
    .src_clk(radio_clk), .src_in(was_open), .dest_clk(bus_clk), .dest_out(seen_open)
  );

  assign bus_enabled = state == OPEN && lease && !bus_reset;
  assign closing = state == CLOSING || (state == OPENING && (stop_pending || !lease));
  assign seal = seal_pending | {8{was_open && !radio_enabled}};
  always @(posedge radio_clk) begin
    if (radio_reset) begin
      was_open <= 0;
      seal_pending <= 0;
    end else begin
      was_open <= radio_enabled;
      seal_pending <= seal & ~seal_ready;
    end
  end

  always @(posedge bus_clk) begin
    if (bus_reset) begin
      state <= CLOSED;
      stop_pending <= 0;
      drained <= 0;
    end else begin
      case (state)
        CLOSED: if (lease && !seen_open) begin
          stop_pending <= 0;
          state <= OPENING;
        end
        OPENING: begin
          if (!lease)
            stop_pending <= 1;
          if (seen_open) begin
            if (stop_pending || !lease) begin
              state <= CLOSING;
              drained <= 0;
            end else
              state <= OPEN;
          end
        end
        OPEN: if (!lease) begin
          state <= CLOSING;
          drained <= 0;
        end
        CLOSING: begin
          drained <= drained | barriers_drained;
          if (&(drained | barriers_drained))
            state <= CLOSED;
        end
      endcase
    end
  end
endmodule
