/*
 * Host port: SPI mode 0, SCK at most clk/12, one command per chip select.
 *
 *   01 addr16 word32...            write program memory
 *   02 addr16 (dummy) word32...    read it back
 *   03 {role,2'b0,engine} pins16 pc16   reset an engine and start it
 *   04 mask                        stop engines
 *   05 (dummy) 5 bytes             {on, fight, overrun, 2'b0}, 4 x {role, m, x, late, rx level, at most 7}
 *   06 engine (free) word16...     queue words to an engine; the reply byte says how many fit
 *   07 engine (count) word16...    take words; the reply byte says how many there are
 *
 * Copyright (c) 2026 Dom0Nom
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none

module obv_host (
    input  wire        clk, rst_n,
    input  wire        sck_i, mosi_i, cs_n_i,   // straight from the pins
    output wire        miso,
    output reg         go_req,
    output reg  [1:0]  go_e, go_role,
    output reg  [15:0] go_pins,
    output reg  [9:0]  go_pc,
    input  wire        go_ack,
    output reg  [3:0]  stop,
    output reg         tx_v,
    output reg  [1:0]  tx_e,
    output reg  [15:0] tx_w,
    output reg         rx_pop,
    output reg  [1:0]  rx_e,
    input  wire [15:0] rx_w,
    input  wire [19:0] tx_n, rx_n,
    output reg         h_req, h_we,
    output reg  [9:0]  h_a,
    output reg  [31:0] h_d,
    input  wire        h_ack, h_qv,
    input  wire [31:0] h_q,
    input  wire [3:0]  on, m, x, late,
    input  wire [7:0]  role,
    input  wire        fight
);
  reg [2:0] sck_s, cs_s;
  reg [1:0] mosi_s;
  always @(posedge clk)
    if (!rst_n) begin sck_s <= 0; cs_s <= 3'b111; mosi_s <= 0; end
    else begin sck_s <= {sck_s[1:0], sck_i}; cs_s <= {cs_s[1:0], cs_n_i}; mosi_s <= {mosi_s[0], mosi_i}; end
  wire rise = sck_s[1] && !sck_s[2] && !cs_s[1];

  reg [2:0]  bits;
  reg [6:0]  sh;
  reg [7:0]  mo, cmd, hi;
  reg [2:0]  idx;          // byte number, saturating at 7
  reg [1:0]  ph;           // byte phase inside a word
  reg [23:0] acc;
  reg [31:0] q;
  reg [4:0]  left;
  reg        over;         // memory had no spare turn in time: a word was not written, or read too late
  assign miso = mo[7];
  wire [7:0] b = {sh, mosi_s[1]};
  wire byte_v = rise && bits == 3'd7;
  wire [1:0] se = idx[1:0] - 2'd1;                 // status: engine shown after this byte
  wire [4:0] fre = 5'd16 - tx_n[5*b[1:0] +: 5];
  wire [4:0] lev = rx_n[5*se +: 5];

  always @(posedge clk) begin
    stop <= 0; tx_v <= 0; rx_pop <= 0;
    if (go_ack) go_req <= 0;
    if (h_ack) h_req <= 0;
    if (h_qv) q <= h_q;
    if (!rst_n) begin
      bits <= 0; sh <= 0; mo <= 0; cmd <= 0; hi <= 0; idx <= 0; ph <= 0; acc <= 0; q <= 0; left <= 0; over <= 0;
      go_req <= 0; go_e <= 0; go_role <= 0; go_pins <= 0; go_pc <= 0; tx_e <= 0; tx_w <= 0; rx_e <= 0;
      h_req <= 0; h_we <= 0; h_a <= 0; h_d <= 0;
    end else if (cs_s[1]) begin
      bits <= 0; idx <= 0; ph <= 0; mo <= 0;
    end else if (rise) begin
      bits <= bits + 3'd1;
      sh <= b[6:0];
      mo <= {mo[6:0], 1'b0};
      if (byte_v) begin
        mo <= 0;
        if (idx != 3'd7) idx <= idx + 3'd1;
        if (idx == 0) begin
          cmd <= b;
          if (b == 8'h05) begin mo <= {on, fight, over, 2'b00}; over <= 0; end
        end else case (cmd)
          8'h01:
            if (idx == 1) hi <= b;
            else if (idx == 2) begin h_a <= {hi[1:0], b} - 10'd1; ph <= 0; end
            else begin
              acc <= {acc[15:0], b}; ph <= ph + 2'd1;
              if (ph == 2'd3) begin
                if (h_req) over <= 1;
                h_req <= 1; h_we <= 1; h_a <= h_a + 10'd1; h_d <= {acc, b};
              end
            end
          8'h02:
            if (idx == 1) hi <= b;
            else if (idx == 2) begin h_a <= {hi[1:0], b}; h_req <= 1; h_we <= 0; ph <= 0; end
            else begin
              ph <= ph + 2'd1;
              case (ph)
                2'd0: begin if (h_req) over <= 1; mo <= q[31:24]; acc <= q[23:0]; h_a <= h_a + 10'd1; h_req <= 1; end
                2'd1: mo <= acc[23:16];
                2'd2: mo <= acc[15:8];
                default: mo <= acc[7:0];
              endcase
            end
          8'h03: case (idx)
            3'd1: if (!go_req) {go_role, go_e} <= {b[7:6], b[1:0]};
            3'd2: hi <= b;
            3'd3: go_pins <= {hi, b};
            3'd4: hi <= b;
            3'd5: begin go_pc <= {hi[1:0], b}; go_req <= 1; end
            default: ;
          endcase
          8'h04: if (idx == 1) stop <= b[3:0];
          8'h05: if (idx <= 3'd4) mo <= {role[2*se +: 2], m[se], x[se], late[se], |lev[4:3] ? 3'd7 : lev[2:0]};
          8'h06:
            if (idx == 1) begin tx_e <= b[1:0]; ph <= 0; mo <= {3'd0, fre}; end
            else if (idx > 3'd2) begin
              ph <= ph ^ 2'd1; hi <= b;
              if (ph[0]) begin tx_v <= 1; tx_w <= {hi, b}; end
            end
          8'h07:
            if (idx == 1) begin rx_e <= b[1:0]; ph <= 0; left <= rx_n[5*b[1:0] +: 5]; mo <= {3'd0, rx_n[5*b[1:0] +: 5]}; end
            else if (left != 0) begin
              ph <= ph ^ 2'd1;
              // Popped with the low byte: a word prepared but never clocked out stays queued.
              if (!ph[0]) mo <= rx_w[15:8];
              else begin mo <= rx_w[7:0]; rx_pop <= 1; left <= left - 5'd1; end
            end
          default: ;
        endcase
      end
    end
  end
endmodule
