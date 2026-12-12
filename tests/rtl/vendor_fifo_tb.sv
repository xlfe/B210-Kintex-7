`timescale 1ns/1ps

module fifo_case #(
    parameter SIZE = 11, WRITE_HALF_PERIOD = 5, READ_HALF_PERIOD = 7
)(output reg done = 0);
  reg i_aclk = 0, o_aclk = 0;
  always #(WRITE_HALF_PERIOD) i_aclk = ~i_aclk;
  // Read edges are even nanoseconds and write edges are odd.
  initial begin
    #1;
    forever #(READ_HALF_PERIOD) o_aclk = ~o_aclk;
  end

  reg reset = 1;
  reg [64:0] i_tdata = 0;
  reg i_tvalid = 0, o_tready = 0;
  wire [64:0] o_tdata;
  wire i_tready, o_tvalid;
`ifdef REFERENCE_XPM
  reference_xpm_fifo #(.WIDTH(65), .SIZE(SIZE)) dut (.*);
`else
  axi_fifo_2clk #(.WIDTH(65), .SIZE(SIZE)) dut (.*);
`endif

  reg [64:0] expected [0:8191];
  reg stalled = 0;
  reg [64:0] stalled_data;
  integer written = 0, read_count = 0, write_stalls = 0, read_stalls = 0;
  integer phase = 0;
  reg drain = 0;

  always @(posedge i_aclk) begin
    if (reset) begin
      written = 0;
      write_stalls = 0;
    end else if (i_tvalid && i_tready) begin
      expected[written] = i_tdata;
      written = written + 1;
    end else if (i_tvalid) begin
      write_stalls = write_stalls + 1;
    end
  end

  always @(negedge o_aclk) begin
    phase = (phase + 1) % 13;
    o_tready = drain && phase < 9;
  end

  always @(posedge o_aclk) begin
    if (reset) begin
      read_count = 0;
      read_stalls = 0;
      stalled = 0;
    end else begin
      if (stalled && (!o_tvalid || o_tdata !== stalled_data))
        $fatal(1, "SIZE=%0d output changed under backpressure", SIZE);
      if (o_tvalid && o_tready) begin
        if (read_count >= written || o_tdata !== expected[read_count])
          $fatal(1, "SIZE=%0d case mismatch at word %0d", SIZE, read_count);
        read_count = read_count + 1;
      end
      stalled = o_tvalid && !o_tready;
      if (stalled) begin
        stalled_data = o_tdata;
        read_stalls = read_stalls + 1;
      end
    end
  end

  task send_words(input integer base, input integer count);
    integer index;
    reg [31:0] id;
    begin
      for (index = 0; index < count; index = index + 1) begin
        @(negedge i_aclk);
        id = base + index;
        i_tdata = {id[0], ~id, id};
        i_tvalid = 1;
        @(posedge i_aclk);
        while (!i_tready) @(posedge i_aclk);
      end
      @(negedge i_aclk);
      i_tvalid = 0;
    end
  endtask

  initial begin
    #300;
    reset = 0;
    #300;
    // Leave data queued, then reset. Subsequent transfers must start fresh.
    send_words(100000, 12);
    #100;
    if (!o_tvalid) $fatal(1, "SIZE=%0d FIFO was empty before reset", SIZE);
    reset = 1;
    #300;
    reset = 0;
    #300;
    if (o_tvalid !== 0) $fatal(1, "SIZE=%0d data leaked across reset", SIZE);
    fork
      send_words(200000, 6000);
      begin
        // Stop the reader long enough to fill even the BRAM and extension.
        #35000;
        drain = 1;
      end
    join
    wait (read_count == 6000);
    #500;
    if (o_tvalid !== 0 || written != 6000 || !write_stalls || !read_stalls)
      $fatal(1, "SIZE=%0d incomplete drain or backpressure coverage", SIZE);
    $display("FIFO_SIZE_%0d_PASS write_half_ns=%0d read_half_ns=%0d words=%0d write_stalls=%0d read_stalls=%0d",
        SIZE, WRITE_HALF_PERIOD, READ_HALF_PERIOD, read_count, write_stalls, read_stalls);
    done = 1;
  end
endmodule

module vendor_fifo_tb;
  wire short_done, radio_done, short_fast_read_done, radio_fast_read_done;
  fifo_case #(.SIZE(0)) short_fifo(short_done);
  fifo_case #(.SIZE(11)) radio_fifo(radio_done);
  fifo_case #(.SIZE(0), .WRITE_HALF_PERIOD(7), .READ_HALF_PERIOD(5))
      short_fast_read(short_fast_read_done);
  fifo_case #(.SIZE(11), .WRITE_HALF_PERIOD(7), .READ_HALF_PERIOD(5))
      radio_fast_read(radio_fast_read_done);
  initial begin
    wait (short_done && radio_done && short_fast_read_done && radio_fast_read_done);
    $finish;
  end
  initial begin
    #500000;
    $fatal(1, "FIFO test timed out");
  end
endmodule
