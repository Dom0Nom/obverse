// The queue against its definition: any one word, watched from the moment it
// enters, comes out unchanged, once, and after exactly the words before it.
  reg f_past = 0;
  always @(posedge clk) f_past <= 1;
  always @* if (!f_past) assume (!rst_n);
  (* anyseq *) reg f_pick;
  reg        f_in = 0;            // the watched word is in the queue ...
  reg [15:0] f_w;
  reg [4:0]  f_ahead;             // ... behind this many others
  wire [3:0] f_at = rp + f_ahead[3:0];
  always @(posedge clk)
    if (!rst_n || flush) f_in <= 0;
    else if (f_in) begin
      if (do_pop) begin f_ahead <= f_ahead - 5'd1; if (f_ahead == 0) f_in <= 0; end
    end else if (do_push && f_pick) begin f_in <= 1; f_w <= d; f_ahead <= n - {4'd0, do_pop}; end
  always @* if (f_past && rst_n) begin
    assert (n <= 5'd16);
    assert (wp == rp + n[3:0]);
    if (f_in) begin
      assert (f_ahead < n);
      assert (w[16*f_at +: 16] == f_w);
      if (f_ahead == 0) assert (q == f_w);
    end
  end
