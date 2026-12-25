`default_nettype none
`timescale 1ns / 1ps
// uio pins are real wires with pull-ups; ext_* lets the test drive them too.
module tb ();
  reg clk, rst_n, ena;
  reg [7:0] ui_in, ext_v, ext_oe;
  wire [7:0] uo_out, uio_out, uio_oe, uio_in;
  genvar i;
  generate for (i = 0; i < 8; i = i + 1) begin : w
    tri1 n;
    assign n = uio_oe[i] ? uio_out[i] : 1'bz;
    assign n = ext_oe[i] ? ext_v[i] : 1'bz;
    assign uio_in[i] = n;
  end endgenerate
`ifdef DUMP
  initial begin $dumpfile("tb.fst"); $dumpvars(0, tb); end
`endif
  // With real delays in the chip, its inputs must not move right at its clock edge.
`ifdef DELAYS
  localparam LATE = 6;
`else
  localparam LATE = 0;
`endif
  wire [7:0] ui, uio;
  wire rst;
  assign #(LATE) ui = ui_in;
  assign #(LATE) uio = uio_in;
  assign #(LATE) rst = rst_n;
  tt_um_dom0nom_obverse user_project (
      .ui_in(ui), .uo_out(uo_out), .uio_in(uio), .uio_out(uio_out), .uio_oe(uio_oe),
      .ena(ena), .clk(clk), .rst_n(rst));
endmodule
