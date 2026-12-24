/*
 * Four engines, their queues, the shared program store port and the pads.
 *
 * Engine t executes in cycles where slot == t. One cycle later it owns the
 * memory port, for its next fetch or for a load or store. A stalled or halted
 * engine needs no fetch, and only then may the host use its turn, so host
 * traffic never changes when an engine executes.
 *
 * Copyright (c) 2026 Dom0Nom
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none

module obv_core (
    input  wire         clk,
    input  wire         rst_n,
    input  wire [15:0]  wires,        // 0-7 uio, 8-11 ignored (read back), 12-15 ui
    output reg  [15:0]  pad_v, pad_oe,
    // memory
    output wire [9:0]   ma,
    output wire         mwe, men,
    output wire [31:0]  md,
    output wire [31:0]  mbm,
    input  wire [31:0]  mq,
    // host
    input  wire         go_req,       // held until go_ack
    input  wire [1:0]   go_e, go_role,
    input  wire [15:0]  go_pins,
    input  wire [9:0]   go_pc,
    output wire         go_ack,
    input  wire [3:0]   stop,
    input  wire         tx_v,
    input  wire [1:0]   tx_e,
    input  wire [15:0]  tx_w,
    input  wire         rx_pop,
    input  wire [1:0]   rx_e,
    output wire [15:0]  rx_w,
    output wire [19:0]  tx_n, rx_n,   // queue levels, 5 bits per engine
    input  wire         h_req, h_we,  // held until h_ack
    input  wire [9:0]   h_a,
    input  wire [31:0]  h_d,
    output wire         h_ack,
    output reg          h_qv,         // read data valid
    output wire [31:0]  h_q,
    output wire [3:0]   on, m, x, late,
    output wire [7:0]   role,
    output reg          fight
);
  reg [1:0] slot;
  reg [15:0] s1, s2;
  always @(posedge clk)
    if (!rst_n) begin slot <= 0; s1 <= 16'hFFFF; s2 <= 16'hFFFF; end
    else begin
      slot <= slot + 2'd1;
      s1 <= {wires[15:12], pad_v[11:8] | ~pad_oe[11:8], wires[7:0]};
      s2 <= s1;
    end
  wire _unused = &{wires[11:8], 1'b0};

  wire [3:0]  req, we, pop, push, done_n;
  wire [39:0] pc, da;
  wire [63:0] dd, rw, pins;
  wire [15:0] sv, soe;
  reg  [127:0] ir;
  reg  [15:0] ldq;
  wire [63:0] txh;
  wire [63:0] rxh;

  // ---------------------------------------------------------------- memory
  // cycle slot+1: address; slot+2: SRAM output; slot+3: q1; slot+4: ir/ldq
  wire [1:0] me = slot - 2'd1;
  reg  [3:0] stalled;                 // no new fetch needed
  reg        req_q, we_q;
  reg  [9:0] da_q;
  reg  [15:0] dd_q;
  wire       steal = h_req && !req_q && (!on[me] || stalled[me]);
  assign h_ack = steal;
  assign ma  = req_q ? da_q : steal ? h_a : pc[10*me +: 10];
  assign mwe = req_q ? we_q : steal && h_we;
  assign men = 1'b1;
  assign md  = req_q ? {16'd0, dd_q} : h_d;
  assign mbm = 32'hFFFF_FFFF;
  reg  [31:0] q1;
  reg  [1:0]  k1, k2;                 // what each stage carries: 0 nothing, 1 fetch, 2 load, 3 host read
  reg  [1:0]  e1, e2;
  assign h_q = q1;
  always @(posedge clk) begin
    q1 <= mq;
    if (!rst_n) begin
      k1 <= 0; k2 <= 0; e1 <= 0; e2 <= 0; h_qv <= 0; req_q <= 0; we_q <= 0; da_q <= 0; dd_q <= 0; stalled <= 0;
      ir <= 0; ldq <= 0;
    end else begin
      req_q <= req[slot] && !go_ack;   // a restart needs this turn for its first fetch
       we_q <= we[slot]; da_q <= da[10*slot +: 10]; dd_q <= dd[16*slot +: 16];
      stalled[slot] <= on[slot] && !done_n[slot] && !go_ack;
      k1 <= req_q ? (we_q ? 2'd0 : 2'd2) : steal ? (h_we ? 2'd0 : 2'd3) : 2'd1;
      e1 <= me; k2 <= k1; e2 <= e1;
      h_qv <= k1 == 2'd3;
      if (k2 == 2'd1) ir[32*e2 +: 32] <= q1;
      if (k2 == 2'd2) ldq <= q1[15:0];
    end
  end

  // ---------------------------------------------------------------- engines
  assign go_ack = go_req && slot == go_e && rst_n;
  genvar g;
  generate for (g = 0; g < 4; g = g + 1) begin : eng
    wire go = go_ack && go_e == g;
    obv_engine u (
        .clk(clk), .rst_n(rst_n), .slot(slot == g), .ir(ir[32*g +: 32]), .mem_q(ldq),
        .mem_req(req[g]), .mem_we(we[g]), .mem_addr(da[10*g +: 10]), .mem_d(dd[16*g +: 16]), .pc(pc[10*g +: 10]),
        .done_o(done_n[g]),
        .go(go), .stop(stop[g]), .go_pc(go_pc), .go_role(go_role), .go_pins(go_pins),
        .tx_empty(tx_n[5*g +: 5] == 5'd0), .tx_word(txh[16*g +: 16]), .tx_pop(pop[g]),
        .rx_full(rx_n[5*g + 4]), .rx_push(push[g]), .rx_word(rw[16*g +: 16]),
        .pin_in(s2), .sig_v(sv[4*g +: 4]), .sig_oe(soe[4*g +: 4]), .pins(pins[16*g +: 16]),
        .on(on[g]), .m(m[g]), .x(x[g]), .late(late[g]), .role(role[2*g +: 2]));
    obv_fifo txq (.clk(clk), .rst_n(rst_n), .flush(go), .push(tx_v && tx_e == g), .d(tx_w),
                  .pop(pop[g]), .q(txh[16*g +: 16]), .n(tx_n[5*g +: 5]));
    obv_fifo rxq (.clk(clk), .rst_n(rst_n), .flush(go), .push(push[g]), .d(rw[16*g +: 16]),
                  .pop(rx_pop && rx_e == g), .q(rxh[16*g +: 16]), .n(rx_n[5*g +: 5]));
  end endgenerate
  assign rx_w = rxh[16*rx_e +: 16];

  // ---------------------------------------------------------------- pads
  // A low from any engine wins; opposite levels in one cycle set `fight`.
  reg [15:0] hi, lo;
  integer i;
  always @* begin
    hi = 0; lo = 0;
    for (i = 0; i < 16; i = i + 1) if (soe[i]) begin
      if (sv[i]) hi[pins[4*i +: 4]] = 1'b1;
      else lo[pins[4*i +: 4]] = 1'b1;
    end
  end
  always @(posedge clk)
    if (!rst_n) begin pad_v <= 0; pad_oe <= 0; fight <= 0; end
    else begin
      pad_v <= hi & ~lo; pad_oe <= hi | lo;
      fight <= (fight && !go_ack) || |(hi & lo);
    end
`ifdef FORMAL_CORE
`include "core.vh"
`endif
endmodule

module obv_fifo (                    // 16 words
    input  wire clk, rst_n, flush, push, pop,
    input  wire [15:0] d,
    output wire [15:0] q,
    output reg  [4:0]  n
);
  reg [255:0] w;
  reg [3:0]   rp, wp;
  assign q = w[16*rp +: 16];
  wire do_push = push && !n[4], do_pop = pop && n != 5'd0;
  always @(posedge clk)
    if (!rst_n || flush) begin n <= 0; rp <= 0; wp <= 0; if (!rst_n) w <= 0; end
    else begin
      if (do_push) begin w[16*wp +: 16] <= d; wp <= wp + 4'd1; end
      if (do_pop) rp <= rp + 4'd1;
      n <= n + {4'd0, do_push} - {4'd0, do_pop};
    end
`ifdef FORMAL_FIFO
`include "fifo.vh"
`endif
endmodule
