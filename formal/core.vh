// Proof obligations of obv_core, included at its end when FORMAL is defined.
// Everything the host and the wires do is arbitrary. The memory behaves like
// the SRAM macro and holds anything.
//
//  1. An engine that executes finds in `ir` the word memory holds at its pc,
//     whatever the host does: host traffic cannot delay or change a program.
//  2. A load returns the addressed word exactly when its second slot needs it.
//  3. A host access that is acknowledged really happens, with the host's
//     address and data, and a read returns the addressed word.
//
// Assumed: nobody writes to the instruction an engine is standing on.
  reg f_past = 0;
  always @(posedge clk) f_past <= 1;
  always @* if (!f_past) assume (!rst_n);

  reg [31:0] f_mem [0:1023];
  reg [31:0] f_mq;
  always @(posedge clk) if (men) begin
    if (mwe) f_mem[ma] <= md; else f_mq <= f_mem[ma];
  end
  always @* assume (mq == f_mq);

  // what a read should deliver, carried along beside the pipeline
  reg [31:0] f_g1, f_g2, f_g3;
  reg        f_l1, f_l2, f_l3;
  always @(posedge clk) begin
    f_g1 <= f_mem[ma]; f_g2 <= f_g1; f_g3 <= f_g2;
    f_l1 <= rst_n && req_q && !we_q; f_l2 <= f_l1 && rst_n; f_l3 <= f_l2 && rst_n;
  end
  always @* if (f_past && rst_n) begin
    if (f_l3) assert (ldq == f_g3[15:0]);
    if (h_qv) assert (h_q == f_g2);
    if (h_ack) assert (ma == h_a && mwe == h_we && (!h_we || md == h_d));
    // helpers
    assert (f_l1 == (k1 == 2'd2)); assert (f_l2 == (k2 == 2'd2));
    if (k1 != 0) assert (f_mq == f_g1);
    if (k2 != 0) assert (q1 == f_g2);
    if (h_qv) assert (k2 == 2'd3);
    if (k1 != 0) assert (e1 == slot - 2'd2);
    if (k2 != 0) assert (e2 == slot - 2'd3);
  end

  genvar f_t;
  generate for (f_t = 0; f_t < 4; f_t = f_t + 1) begin : f_eng
    wire [9:0]  f_pc   = pc[10*f_t +: 10];
    wire [31:0] f_word = f_mem[f_pc];
    wire [31:0] f_ir   = ir[32*f_t +: 32];
    wire [1:0]  f_ph   = slot - f_t[1:0];
    always @* if (f_past && rst_n) begin
      if (mwe && on[f_t]) assume (ma != f_pc);
      if (on[f_t]) case (f_ph)
        2'd0: assert (f_ir == f_word);                                  // the claim
        2'd1: if (stalled[f_t] || req_q) assert (f_ir == f_word);
        2'd2: assert ((k1 == 2'd1 ? f_mq : f_ir) == f_word);
        2'd3: assert ((k2 == 2'd1 ? q1 : f_ir) == f_word);
      endcase
    end
    always @(posedge clk) if (f_past && rst_n) begin
      cover (f_ph == 0 && on[f_t] && h_req && f_pc == 10'd5);
    end
  end endgenerate
