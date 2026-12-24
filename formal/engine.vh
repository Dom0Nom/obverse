// Proof obligations of obv_engine, included at its end when FORMAL is defined.
// Instructions, memory, queues and wires are arbitrary.
//
//  1. A sniffer never drives: started in role M, and not told otherwise by its
//     own program, an engine enables no output, whatever the program is.
//  2. No action belongs to both sides, so the two ends of a conversation that
//     execute the same beat never both drive a wire.
//  3. A signal set to open drain is never driven high, and is let go for a 1.
//  4. After the host's stop the engine drives nothing and stays off.
//  5. A target may only pull the clock low out of turn, and only when stretching.
  reg f_past = 0;
  always @(posedge clk) f_past <= 1;
  always @* if (!f_past) assume (!rst_n);

  // 1: assumed here and nowhere else through this constant
  (* anyconst *) reg f_sniffer;
  always @* if (f_sniffer) begin
    if (go) assume (go_role == 2'd2);
    if (slot && op == 2'd0 && (fn == SET || fn == SETI)) assume (sp != 4'd6);
  end
  always @* if (f_past && rst_n) begin
    if (f_sniffer) begin
      assert (sig_oe == 4'd0);
      assert (role == 2'd2 && oe == 4'd0 && !hold);
    end
    assert ((sig_oe & sig_v & od) == 4'd0);
    assert ((sig_oe & od & out & {3'b111, !hold}) == 4'd0);
    assert (role != 2'd3);
  end

  // 2
  (* anyseq *) reg [3:0] f_act;
  always @* assert (!(mine(f_act, 2'd0) && mine(f_act, 2'd1)) && !mine(f_act, 2'd2));

  // 4
  always @(posedge clk) if (f_past && rst_n && $past(rst_n && stop && !go)) begin
    assert (sig_oe == 4'd0 && !on);
  end

  // 5
  always @* if (f_past && rst_n && sig_oe[0] && !oe[0]) assert (hold && !sig_v[0]);
