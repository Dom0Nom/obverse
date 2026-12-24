/*
 * Obverse: a protocol processor whose programs describe the wire, not a side.
 * Top level: program memory, core, host port, pin map. See docs/architecture.md.
 *
 * Copyright (c) 2026 Dom0Nom
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none

module tt_um_dom0nom_obverse (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);
  // Reset leaves synchronously with the clock.
  reg [1:0] rs;
  always @(posedge clk) rs <= {rs[0], rst_n};
  wire rn = rs[1];

  wire [15:0] pad_v, pad_oe, go_pins, tx_w, rx_w;
  wire [9:0]  ma, go_pc, h_a;
  wire        mwe, men, go_req, go_ack, tx_v, rx_pop, h_req, h_we, h_ack, h_qv, fight, miso;
  wire [31:0] md, mbm, mq, h_d, h_q;
  wire [1:0]  go_e, go_role, tx_e, rx_e;
  wire [3:0]  stop, on, m, x, late;
  wire [7:0]  role;
  wire [19:0] tx_n, rx_n;

  obv_core core (
      .clk(clk), .rst_n(rn), .wires({ui_in[3:0], 4'h0, uio_in}), .pad_v(pad_v), .pad_oe(pad_oe),
      .ma(ma), .mwe(mwe), .men(men), .md(md), .mbm(mbm), .mq(mq),
      .go_req(go_req), .go_e(go_e), .go_role(go_role), .go_pins(go_pins), .go_pc(go_pc), .go_ack(go_ack), .stop(stop),
      .tx_v(tx_v), .tx_e(tx_e), .tx_w(tx_w), .rx_pop(rx_pop), .rx_e(rx_e), .rx_w(rx_w), .tx_n(tx_n), .rx_n(rx_n),
      .h_req(h_req), .h_we(h_we), .h_a(h_a), .h_d(h_d), .h_ack(h_ack), .h_qv(h_qv), .h_q(h_q),
      .on(on), .m(m), .x(x), .late(late), .role(role), .fight(fight));

  obv_host host (
      .clk(clk), .rst_n(rn), .sck_i(ui_in[5]), .mosi_i(ui_in[6]), .cs_n_i(ui_in[7]), .miso(miso),
      .go_req(go_req), .go_e(go_e), .go_role(go_role), .go_pins(go_pins), .go_pc(go_pc), .go_ack(go_ack), .stop(stop),
      .tx_v(tx_v), .tx_e(tx_e), .tx_w(tx_w), .rx_pop(rx_pop), .rx_e(rx_e), .rx_w(rx_w), .tx_n(tx_n), .rx_n(rx_n),
      .h_req(h_req), .h_we(h_we), .h_a(h_a), .h_d(h_d), .h_ack(h_ack), .h_qv(h_qv), .h_q(h_q),
      .on(on), .m(m), .x(x), .late(late), .role(role), .fight(fight));

  wire [43:0] mi;          // the memory's inputs, held long enough after the clock edge
  obv_hold hold [43:0] (.a({mwe, !mwe, ma, md}), .x(mi));
  RM_IHPSG13_1P_1024x32_c2_bm_bist sram (
      .A_CLK(clk), .A_MEN(men), .A_WEN(mi[43]), .A_REN(mi[42]), .A_ADDR(mi[41:32]), .A_DIN(mi[31:0]), .A_DLY(1'b1), .A_DOUT(mq),
      .A_BM(mbm), .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0), .A_BIST_WEN(1'b0), .A_BIST_REN(1'b0),
      .A_BIST_ADDR(10'd0), .A_BIST_DIN(32'd0), .A_BIST_BM(32'd0));

  assign uio_out = pad_v[7:0];
  assign uio_oe  = pad_oe[7:0];
  // 8-11 are outputs only; an undriven one reads as 1, like a pulled-up wire
  wire [3:0] po = pad_v[11:8] | ~pad_oe[11:8];
  reg [2:0] st;            // rx words waiting, a fault, an engine running
  always @(posedge clk) st <= rn ? {|on, |m | |x | |late | fight, |rx_n} : 3'd0;
  assign uo_out = {po[3], st, miso, po[2:0]};
  wire _unused = &{ena, ui_in[4], pad_v[15:12], pad_oe[15:12], 1'b0};
endmodule

// The SRAM wants its inputs steady for up to 1 ns after the clock edge and with
// edges faster than 0.6 ns. Left to itself the flow ends each of these nets in a
// weak delay gate far from the macro. This has the same delay and a strong end.
module obv_hold (input wire a, output wire x);
`ifdef SIM
  assign x = a;
`else
  wire [1:0] d;
  sg13cmos5l_dlygate4sd3_1 d0 (.A(a), .X(d[0]));
  sg13cmos5l_dlygate4sd3_1 d1 (.A(d[0]), .X(d[1]));
  sg13cmos5l_buf_8 b (.A(d[1]), .X(x));
`endif
endmodule
