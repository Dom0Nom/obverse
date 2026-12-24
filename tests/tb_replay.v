// Drives obv_core from a recorded run and compares its state every clock.
`timescale 1ns/1ps
module tb;
  reg clk = 0, rst_n = 0;
  reg [15:0] wires = 16'hFFFF;
  wire [15:0] pad_v, pad_oe, rx_w;
  wire [9:0] ma; wire mwe, men; wire [31:0] md, mbm; reg [31:0] mq;
  reg [31:0] go = 0; reg [18:0] pu = 0; reg [6:0] po = 0;
  reg h_busy = 0; reg [9:0] h_addr = 0;
  wire go_ack, h_ack, h_qv, fight; wire [31:0] h_q; wire [19:0] tx_n, rx_n; wire [3:0] on, m, x, late; wire [7:0] role;
  obv_core dut (.clk(clk), .rst_n(rst_n), .wires(wires), .pad_v(pad_v), .pad_oe(pad_oe),
    .ma(ma), .mwe(mwe), .men(men), .md(md), .mbm(mbm), .mq(mq),
    .go_req(go[30]), .go_e(go[29:28]), .go_role(go[27:26]), .go_pins(go[25:10]), .go_pc(go[9:0]), .go_ack(go_ack),
    .stop(po[6:3]), .tx_v(pu[18]), .tx_e(pu[17:16]), .tx_w(pu[15:0]), .rx_pop(po[2]), .rx_e(po[1:0]), .rx_w(rx_w),
    .tx_n(tx_n), .rx_n(rx_n), .h_req(h_busy), .h_we(1'b0), .h_a(h_addr), .h_d(32'd0), .h_ack(h_ack), .h_qv(h_qv),
    .h_q(h_q), .on(on), .m(m), .x(x), .late(late), .role(role), .fight(fight));
  reg [31:0] mem [0:1023];
  // the host reads memory whenever it is let in: this must not disturb any engine
  always @(posedge clk) begin
    if (men) begin if (mwe) mem[ma] <= md; else mq <= mem[ma]; end
    h_busy <= rst_n; if (h_ack) h_addr <= h_addr + 7;
  end
  localparam W = 255;
  wire [W-1:0] st [0:3];
  genvar g;
  generate for (g = 0; g < 4; g = g + 1) begin : pk
    assign st[g] = {dut.eng[g].u.pc, dut.eng[g].u.on, dut.eng[g].u.role, dut.eng[g].u.cfg, dut.eng[g].u.n,
      dut.eng[g].u.f, dut.eng[g].u.m, dut.eng[g].u.x, dut.eng[g].u.z, dut.eng[g].u.late, dut.eng[g].u.mem2,
      dut.eng[g].u.nxt_v, dut.eng[g].u.cur_v, dut.eng[g].u.cnt, dut.eng[g].u.mcnt, dut.eng[g].u.sampled,
      dut.eng[g].u.armed, dut.eng[g].u.acnt, dut.eng[g].u.waiting, dut.eng[g].u.early, dut.eng[g].u.lvl,
      dut.eng[g].u.run, dut.eng[g].u.last, dut.eng[g].u.out, dut.eng[g].u.oe, dut.eng[g].u.flip, dut.eng[g].u.rep, dut.eng[g].u.hold, dut.eng[g].u.sin,
      dut.eng[g].u.snap, dut.eng[g].u.r0, dut.eng[g].u.r1, dut.eng[g].u.r2, dut.eng[g].u.r3, dut.eng[g].u.d,
      dut.eng[g].u.e, dut.eng[g].u.c, dut.eng[g].u.p};
  end endgenerate
  string dir; integer fd;integer  rc, cyc, bad, i;
  reg [15:0] w_n, ev, eoe; reg [31:0] go_n; reg [18:0] pu_n; reg [6:0] po_n; reg [3:0] live; reg [W-1:0] want [0:3];
  always #5 clk = ~clk;
  initial begin
    rc = $value$plusargs("dir=%s", dir);
    $readmemh({dir, "/mem.hex"}, mem);
    fd = $fopen({dir, "/stim.txt"}, "r");
    repeat (4) @(negedge clk);
    bad = 0; cyc = 0;
    while (dut.slot != 0) @(negedge clk);
    rst_n = 1;
    while (!$feof(fd) && bad < 3) begin
      rc = $fscanf(fd, "%h %h %h %h %h %h %h %h %h %h %h\n", w_n, go_n, pu_n, po_n, ev, eoe, live, want[0], want[1], want[2], want[3]);
      if (rc == 11) begin
        wires = w_n; go = go_n; pu = pu_n; po = po_n;
        @(negedge clk);              // state after the clock
        if ((pad_v & pad_oe) !== ev || pad_oe !== eoe) begin
          $display("PADS cycle %0d rtl %h/%h model %h/%h", cyc, pad_v & pad_oe, pad_oe, ev, eoe); bad = bad + 1; end
        for (i = 0; i < 4; i = i + 1)
          if (live[i] && st[i] !== want[i]) begin
            $display("DIFF %0d %0d %h %h", cyc, i, st[i], want[i]); bad = bad + 1; end
        cyc = cyc + 1;
      end
    end
    if (bad == 0 && cyc > 100) $display("REPLAY OK %0d cycles, %0d host reads", cyc, h_addr);
    $finish;
  end
endmodule
