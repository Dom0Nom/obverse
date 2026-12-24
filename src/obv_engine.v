/*
 * One engine: registers, beat unit and instruction execution.
 * Mirrors obverse/sim.py (class Engine) cycle for cycle.
 *
 * A beat says what up to four wires do and which side does it. `role` decides
 * whether this engine performs that side (drive) or observes it (sample).
 *
 * Copyright (c) 2026 Dom0Nom
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none

module obv_engine (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        slot,        // this engine executes in this cycle
    input  wire [31:0] ir,          // instruction at pc, valid in the slot
    input  wire [15:0] mem_q,       // load data, valid in the second slot
    output wire        mem_req,     // first slot of ld/st
    output wire        mem_we,
    output wire [9:0]  mem_addr,
    output wire [15:0] mem_d,
    output reg  [9:0]  pc,
    output wire        done_o,
    // host
    input  wire        go, stop,    // go: reset the engine and start it
    input  wire [9:0]  go_pc,
    input  wire [1:0]  go_role,
    input  wire [15:0] go_pins,
    input  wire        tx_empty,
    input  wire [15:0] tx_word,
    output wire        tx_pop,
    input  wire        rx_full,
    output wire        rx_push,
    output wire [15:0] rx_word,
    // wires
    input  wire [15:0] pin_in,      // synchronised pins
    output wire [3:0]  sig_v, sig_oe,
    output reg  [15:0] pins,
    output reg         on, m, x, late,
    output reg  [1:0]  role
);
  localparam LAT = 5;
  localparam V0 = 3'd2, V1 = 3'd3, VD = 3'd4, VND = 3'd5, VF = 3'd6, VE = 3'd7;
  localparam MOV = 0, ADD = 1, SUB = 2, AND = 3, OR = 4, XOR = 5, SHL = 6, SHR = 7, CMP = 8, LI = 9, ADDI = 10,
             ANDI = 11, XORI = 12, CMPI = 13, SET = 14, SETI = 15, PULL = 16, PUSH = 17, LD = 18, ST = 19,
             SYNC = 20, HALT = 21, HAS = 23, SWP = 24, NOTR = 25;

  reg  [15:0] r0, r1, r2, r3, d, e, c, p, t0, t1, t2, t3, n;
  reg  [9:0]  lr;
  reg  [15:0] cfg;
  reg         f, z, mem2;
  // Beat words keep only the bits the beat unit uses: [27] stuffed bit, [26] timeout, [25] crc, [21] mid, [20:0].
  reg         cur_v, nxt_v;
  reg  [31:0] nxt;
  reg  [15:0] cur_act;
  reg  [1:0]  cur_t;
  reg         cur_mid, cur_crc, cur_stf;
  reg  [15:0] cnt, mcnt;
  reg         sampled, armed, waiting, early;
  reg  [7:0]  rep;                // further repeats of the queued beat
  reg  [2:0]  acnt;
  reg         lvl, last;
  reg  [3:0]  run;
  reg  [3:0]  out, oe, flip, sin, sprev, snap;
  reg         hold;

  wire        c_msb = cfg[4], c_nrzi = cfg[5], c_stretch = cfg[6], c_arb = cfg[7], c_resync = cfg[8], c_any = cfg[9];
  wire [3:0]  od = cfg[13:10];
  wire        c_pair = cfg[14] && !cfg[15], c_halves = cfg[15] && !cfg[14], c_clk = cfg[15] && cfg[14];

  // ================================================================ beat unit
  function mine; input [3:0] a; input [1:0] ro; mine = (a[2:0] >= 3'd2) && (ro == {1'b0, a[3]}); endfunction
  function is_var; input [2:0] v; is_var = v[2]; endfunction

  wire over0     = !cur_v || cnt == 16'd0;
  wire mz        = mcnt == 16'd0;
  wire unsampled = cur_v && !sampled;
  wire mid_open  = cur_v && cur_mid && !sampled;
  wire follower  = role != 2'd0;
  wire edge0     = c_resync && follower && cur_v && cur_mid && (sin[0] ^ sprev[0]);
  wire early_now = edge0 && !mid_open && !over0;
  wire over      = over0 || early_now;

  wire        paced = nxt[20];
  wire [1:0]  pk    = nxt[19:18];
  wire [3:0]  pact  = nxt[4*pk +: 4];
  wire        want  = pact[0];
  wire        own   = mine(pact, role);

  // decisions
  wire start_free = nxt_v && !paced && !mid_open && over;
  wire mid_hit    = mid_open && !edge0 && mz;
  // A self-timed beat never starts in the cycle that samples; a paced one may arm the cycle after.
  wire do_arm     = nxt_v && paced && own && !armed && over && !mid_open;
  wire wait_now   = nxt_v && paced && !(own && !armed) && !mid_open;
  wire enter_wait = wait_now && over && !armed;   // the timeout runs from here
  wire level_ok   = (sin[pk] == want) && !(own && acnt != 3'd0);
  wire expired    = nxt[26] && armed && mz;
  wire start_hit  = wait_now && (level_ok || expired);
  wire start      = start_free || start_hit;
  wire do_sample  = mid_hit || (unsampled && start);
  wire [3:0] s    = start_hit ? sprev : sin;       // value just before the edge
  wire do_drive   = start_free || do_arm || (start_hit && !own);

  // ---- sample: every party, the driver included, reads the wire
  wire [3:0] top = cfg[3:0];
  wire [15:0] wmask = 16'hFFFF >> (4'd15 - top);
  function [15:0] shin; input [15:0] v; input b; input msb; input [3:0] w; input [15:0] mk;
    shin = msb ? ({v[14:0], b} & mk) : (((v & mk) >> 1) | ({15'd0, b} << w));
  endfunction
  integer k, j;
  reg         s_d, s_e, s_eb, s_f, s_fb, s_bad, s_lost, s_any, s_first, s_db, s_raw, s_isd, s_hi, s_lo;
  reg  [2:0]  v;
  always @* begin
    s_raw = 0; s_hi = 0; s_lo = 0; s_d = 0; s_e = 0; s_eb = 0; s_f = 0; s_fb = 0; s_bad = 0; s_lost = 0; s_any = 0; s_first = 0; s_isd = 0;
    v = 0;
    for (k = 3; k >= 0; k = k - 1) begin          // the lowest signal wins
      v = cur_act[4*k +: 3];
      if (v >= 3'd2) begin
        s_any = 1; s_first = s[k]; s_isd = (v == VD || v == VND);
        if (mine(cur_act[4*k +: 4], role) && od[k] && out[k] && !s[k] && v != VF && !cur_stf) s_lost = 1;
      end
      if ((v == V0 || v == V1) && s[k] != v[0]) s_bad = 1;
      if (v == VF) begin s_f = 1; s_fb = s[k]; end
      if (v == VE) begin s_e = 1; s_eb = s[k]; end
      if (v == VD || v == VND) begin
        s_d = 1; s_raw = s[k] ^ v[0];
        if (s_raw) s_hi = 1; else s_lo = 1;
      end
    end
    s_db = c_nrzi ? ~(s_raw ^ lvl) : s_raw;
  end
  wire        s_end   = c_pair && s_hi && s_lo;     // both wires of the pair equal: the end
  wire        s_bv    = do_sample && s_d && !s_end;
  wire        s_dv    = s_bv && !cur_stf;          // a stuffed bit is only checked
  wire        s_k0    = c_nrzi && (cur_act[2:0] == V0 || cur_act[2:0] == V1);   // a constant sets the level too
  wire        s_bit   = s_isd ? s_db : s_first;
  wire [15:0] d_s     = s_dv ? shin(d, s_db, c_msb, top, wmask) : d;
  wire        lvl_s   = (do_sample && s_end) ? 1'b1 : s_bv ? s_raw : (do_sample && s_k0) ? s[0] : lvl;
  wire        cfb     = (c_msb ? c[15] : c[0]) ^ s_db;
  wire [15:0] c_s     = (c_msb ? {c[14:0], 1'b0} : {1'b0, c[15:1]}) ^ (cfb ? p : 16'd0);
  wire [3:0]  run_inc = (run == 4'd15) ? 4'd15 : run + 4'd1;
  wire [3:0]  run_s   = c_any ? (s_bit == last ? run_inc : 4'd1) : (s_bit ? run_inc : 4'd0);
  wire        lost    = do_sample && s_lost && c_arb;
  wire [1:0]  role_s  = lost ? 2'd1 : role;

  // ---- drive: the head of d and e after this cycle's sample, without waiting for the shift
  wire [3:0] hd = c_msb ? top : 4'd0;
  wire       d_head = s_dv ? (c_msb ? (top == 0 ? s_db : d[top - 4'd1]) : (top == 0 ? s_db : d[1])) : d[hd];
  wire       e_new  = do_sample && s_e && !c_clk;
  wire       e_head = e_new ? (c_msb ? (top == 0 ? s_eb : e[top - 4'd1]) : (top == 0 ? s_eb : e[1])) : e[hd];
  wire       f_s    = (do_sample && s_d && c_pair) ? s_end : (do_sample && s_f) ? s_fb : f;
  wire       last_s = (do_sample && s_any && !s_end) ? s_bit : last;
  wire       d_bit  = nxt[27] ? c_any && !last_s : d_head;      // a stuffed bit breaks the run
  wire       d_wire = c_nrzi ? ~(d_bit ^ lvl_s) : d_bit;
  wire       d_low  = c_pair && f_s;
  reg  [3:0] out_n, oe_n, flip_n;
  reg  [3:0] a;
  always @* begin
    j = 0; out_n = out; oe_n = lost ? 4'd0 : oe; flip_n = flip; a = 0;
    if (mcnt == LAT) begin out_n = out ^ flip; flip_n = 4'd0; end      // second half of the beat
    if (do_drive) for (j = 0; j < 4; j = j + 1) begin
      a = nxt[4*j +: 4];
      if (a != 4'd0) begin
        oe_n[j] = mine(a, role_s);
        flip_n[j] = mine(a, role_s) && ((c_halves && a[2] && a[2:0] != VF) || (c_clk && a[2:0] == VE));
        if (mine(a, role_s)) case (a[2:0])
          V0: out_n[j] = 1'b0;
          V1: out_n[j] = 1'b1;
          VD: out_n[j] = (d_wire && !d_low) ^ c_halves;
          VND: out_n[j] = (!d_wire && !d_low) ^ c_halves;
          VF: out_n[j] = f_s;
          default: out_n[j] = e_head ^ (c_halves || c_clk);
        endcase
      end
    end
  end

  // ---- timers
  wire [1:0]  dsel  = (mid_open && edge0) ? cur_t : nxt[17:16];
  wire [15:0] dur   = dsel[1] ? (dsel[0] ? t3 : t2) : (dsel[0] ? t1 : t0);
  wire [15:0] half  = {1'b0, dur[15:1]};
  wire        seen  = start_hit || (start_free && (early || early_now)) || (mid_open && edge0);
  wire [15:0] ld_c  = (dur > (seen ? 16'd1 + LAT : 16'd1)) ? dur - (seen ? 16'd1 + LAT : 16'd1) : 16'd0;
  wire [15:0] ld_m  = seen ? (half == 0 ? 16'd0 : half - 16'd1) : half + (LAT - 1);
  // a signal takes part when its low three bits are >= 2
  wire        nxt_parts = |nxt[2:1] | |nxt[6:5] | |nxt[10:9] | |nxt[14:13];
  wire        carries = cur_v && (is_var(cur_act[2:0]) | is_var(cur_act[6:4]) | is_var(cur_act[10:8]) | is_var(cur_act[14:12]));
  wire        quiet = !nxt_v && (sampled || !carries);
  // Values an outstanding beat may still change or need.
  function has_d; input [15:0] w; has_d = w[2:1] == 2'd2 || w[6:5] == 2'd2 || w[10:9] == 2'd2 || w[14:13] == 2'd2; endfunction
  function has_v; input [15:0] w; input [2:0] q; has_v = w[2:0] == q || w[6:4] == q || w[10:8] == q || w[14:12] == q; endfunction
  wire        nb = nxt_v && has_d(nxt[15:0]), cb = unsampled && has_d(cur_act);
  wire        nd = nb && !nxt[27], cd = cb && !cur_stf;
  wire        pend_d = nd || cd;
  wire        pend_e = (nxt_v && has_v(nxt[15:0], VE)) || (unsampled && has_v(cur_act, VE));
  wire        pend_f = (nxt_v && has_v(nxt[15:0], VF)) || (unsampled && has_v(cur_act, VF)) || ((nb || cb) && c_pair);
  wire        pend_c = (nd && nxt[25]) || (cd && cur_crc);

  // ================================================================ execute
  wire [1:0]  op   = ir[31:30];
  wire [4:0]  fn   = ir[26:22];
  wire [2:0]  rd   = ir[21:19], rs = ir[18:16];
  wire [15:0] imm  = ir[15:0];
  wire        pred = role[1] ? ir[29] : role[0] ? ir[28] : ir[27];
  wire        exec = slot && on;
  function [15:0] rsel; input [2:0] i;
    case (i)
      3'd0: rsel = r0; 3'd1: rsel = r1; 3'd2: rsel = r2; 3'd3: rsel = r3;
      3'd4: rsel = d; 3'd5: rsel = e; 3'd6: rsel = c; default: rsel = p;
    endcase
  endfunction
  reg [15:0] ra, rb;
  always @* begin
    case (rd) 3'd0: ra = r0; 3'd1: ra = r1; 3'd2: ra = r2; 3'd3: ra = r3; 3'd4: ra = d; 3'd5: ra = e; 3'd6: ra = c; default: ra = p; endcase
    case (rs) 3'd0: rb = r0; 3'd1: rb = r1; 3'd2: rb = r2; 3'd3: rb = r3; 3'd4: rb = d; 3'd5: rb = e; 3'd6: rb = c; default: rb = p; endcase
  end

  wire is_beat = op == 2'd2, is_pick = op == 2'd3;
  wire is_ctl  = op == 2'd1 && pred, is_cmp = op == 2'd0 && pred;
  wire [3:0] sp = (fn == SET) ? imm[3:0] : {rs[0], rd};
  wire uses_rs = fn <= CMP || fn == LD || fn == ST || fn == SET || fn == SWP || fn == NOTR;
  wire uses_rd = !(fn == SET || fn == SETI || fn == SYNC || fn == HALT || fn == 5'd22 || fn == HAS);
  wire is_set  = fn == SET || fn == SETI;
  function hazard; input [2:0] i; input hd, he, hc;
    hazard = (i == 3'd4 && hd) || (i == 3'd5 && he) || (i[2:1] == 2'd3 && hc);
  endfunction
  wire busy_c  = (uses_rd && hazard(rd, pend_d, pend_e, pend_c)) || (uses_rs && hazard(rs, pend_d, pend_e, pend_c)) ||
                 (((is_set && sp < 4'd7) || fn == SYNC || fn == HALT) && !quiet) ||
                 (((is_set && sp == 4'd8) || fn == HAS) && pend_f);
  wire is_mem = fn == LD || fn == ST;
  wire hold_c = busy_c || (fn == PULL && tx_empty) || (fn == PUSH && rx_full) || (is_mem && !mem2);
  // pick
  function pk1; input [1:0] val; input now; input was; pk1 = val == 2'd2 ? now != was : (val[1] ? 1'b0 : now == val[0]); endfunction
  wire pa = pk1(ir[26:25], sin[ir[28:27]], snap[ir[28:27]]);
  wire pb = pk1(ir[22:21], sin[ir[24:23]], snap[ir[24:23]]);
  wire picker = role == {1'b0, ir[29]};
  // control
  wire [3:0] cc = ir[26:23];
  reg  take;
  always @* case (cc)
    4'd1: take = f;
    4'd2: take = !f;
    4'd3: take = m;
    4'd4: take = !m;
    4'd5: take = x;
    4'd6: take = z;
    4'd7: take = !z;
    4'd8: take = run >= ir[19:16];
    4'd9: take = n != 16'd1;
    default: take = 1'b1;
  endcase
  wire need_f = cc == 4'd1 || cc == 4'd2;
  wire need_q = cc == 4'd5 || cc == 4'd8;
  wire need_s = cc == 4'd3 || cc == 4'd4;
  wire hold_b = (need_q && !quiet) || (need_f && pend_f) || (need_s && !(!nxt_v && sampled));

  wire unsure = !op[1] && ir[29:27] != 3'd7 && c_arb && !quiet;     // who we are is still being decided
  wire stall = unsure || ((is_beat || is_pick) && nxt_v) || (is_pick && (picker ? pend_f : !pa && !pb)) || (is_ctl && hold_b) || (is_cmp && hold_c);
  wire done  = exec && !stall;
  assign done_o = done;
  wire do_c  = done && is_cmp, do_b = done && is_ctl;

  // One adder: add, sub, compare and addresses.
  wire        use_imm = fn == ADDI || fn == ANDI || fn == XORI || fn == CMPI || fn == LI;
  wire [15:0] opb = use_imm ? imm : rb;
  wire        subt = fn == SUB || fn == CMP || fn == CMPI;
  wire [15:0] sum = ra + (opb ^ {16{subt}}) + {15'd0, subt};
  reg  [15:0] res;
  always @* case (fn)
    MOV, LI: res = opb;
    ADD, SUB, CMP, ADDI, CMPI: res = sum;
    AND, ANDI: res = ra & opb;
    OR: res = ra | opb;
    XOR, XORI: res = ra ^ opb;
    SHL: res = ra << rb[3:0];
    SHR: res = ra >> rb[3:0];
    PULL: res = tx_word;
    SWP: res = rb;
    NOTR: res = ~rb;
    default: res = mem_q;
  endcase
  wire wr_rd = do_c && (fn <= SHR || (fn >= LI && fn <= XORI) || fn == PULL || fn == LD || fn == SWP || fn == NOTR);
  wire wr_z  = do_c && ((fn >= ADD && fn <= CMP) || (fn >= ADDI && fn <= CMPI));
  wire wr_sp = do_c && (fn == SET || fn == SETI);
  wire [15:0] spv = fn == SET ? rb : imm;

  assign tx_pop   = do_c && fn == PULL;
  assign rx_push  = do_c && fn == PUSH;
  assign rx_word  = ra;
  assign mem_req  = exec && is_cmp && is_mem && !mem2 && !busy_c && !unsure;
  assign mem_we   = fn == ST;
  assign mem_addr = rb[9:0] + imm[9:0];
  assign mem_d    = ra;

  wire [9:0] pc1 = pc + 10'd1;
  wire loop_back = ir[24] && n != 16'd1;
  reg  [9:0] pc_n;
  always @* begin
    pc_n = pc1;
    if (is_beat) begin if (loop_back) pc_n = pc - {8'd0, ir[23:22]}; end
    else if (is_pick) begin if (picker ? f : pa) pc_n = ir[9:0]; end
    else if (is_ctl && take) pc_n = cc == 4'd11 ? lr : ir[9:0];
  end

  // ================================================================ state
  always @(posedge clk) begin
    sprev <= sin;
    sin <= {pin_in[pins[15:12]], pin_in[pins[11:8]], pin_in[pins[7:4]], pin_in[pins[3:0]]};
    if (!rst_n || go) begin                  // a start in the same cycle wins over stop
      pc <= go ? go_pc : 10'd0; lr <= 0; on <= go;
      role <= !go || go_role[1] ? 2'd2 : go_role; pins <= go ? go_pins : 16'h3210;
      r0 <= 0; r1 <= 0; r2 <= 0; r3 <= 0; d <= 0; e <= 0; c <= 0; p <= 0;
      t0 <= 0; t1 <= 0; t2 <= 0; t3 <= 0; cfg <= 0; n <= 0; f <= 0; m <= 0; x <= 0; z <= 0; late <= 0; mem2 <= 0;
      cur_v <= 0; nxt_v <= 0; nxt <= 0; cur_act <= 0; cur_t <= 0; cur_mid <= 0; cur_crc <= 0; cur_stf <= 0;
      cnt <= 0; mcnt <= 0; acnt <= 0; sampled <= 1; armed <= 0; waiting <= 0; early <= 0;
      lvl <= 1; run <= 0; last <= 0; out <= 0; oe <= 0; flip <= 0; rep <= 0; hold <= 0; snap <= 0;
      if (!rst_n) begin sin <= 4'hF; sprev <= 4'hF; end
    end else begin
      // ---- beat unit
      out <= out_n; oe <= oe_n; flip <= flip_n;
      cnt <= (start || (mid_open && edge0)) ? ld_c : early_now ? 16'd0 : (cnt == 0 ? 16'd0 : cnt - 16'd1);
      mcnt <= (start || (mid_open && edge0)) ? ld_m : (do_arm || enter_wait) ? t3 : (mz ? 16'd0 : mcnt - 16'd1);
      acnt <= do_arm ? LAT - 1 : (acnt == 0 ? 3'd0 : acnt - 3'd1);
      if (do_sample) begin
        sampled <= 1;
        lvl <= lvl_s;
        if (s_dv) begin d <= d_s; if (cur_crc) c <= c_s; end
        if (e_new) e <= shin(e, s_eb, c_msb, top, wmask);
        f <= f_s;
        if (s_end) run <= 4'd15;
        else if (s_any) begin run <= run_s; last <= s_bit; end
        if (s_bad || lost || (s_bv && cur_stf && s_db != (c_any && !last))) m <= 1;
        role <= role_s;
      end
      if (early_now) early <= 1;
      if (do_arm || enter_wait) begin armed <= 1; waiting <= 1; end
      if (enter_wait || (!nxt_v && over && !mid_open)) waiting <= 1;
      if (start) begin
        cur_v <= 1; nxt_v <= rep != 8'd0;
        if (rep != 8'd0) rep <= rep - 8'd1;
        cur_act <= nxt[15:0]; cur_t <= nxt[17:16]; cur_mid <= nxt[21]; cur_crc <= nxt[25]; cur_stf <= nxt[27];
        sampled <= !nxt_parts; armed <= 0; waiting <= 0; early <= 0;
      end
      if (start_free && over0 && cur_v && waiting) late <= 1;
      if (start_hit) begin snap <= sin; if (!level_ok) x <= 1; end
      if (c_stretch && role == 2'd1 && on && !nxt_v && sprev[0] && !sin[0]) hold <= 1;
      else if (start_hit && !own && c_stretch && role_s == 2'd1 && pk == 2'd0 && !want) hold <= 1;
      else if (nxt_v && paced && !mid_open && pk == 2'd0 && want && over) hold <= 0;

      // ---- instruction
      if (exec && is_cmp && is_mem && !busy_c && !unsure) mem2 <= !mem2;
      if (done) begin
        pc <= pc_n;
        if (is_beat) begin
          nxt <= ir; nxt_v <= 1;
          rep <= (ir[28] && n[7:0] != 8'd0) ? n[7:0] - 8'd1 : 8'd0;
          if (ir[24]) n <= n - 16'd1;
        end
      end
      if (do_b) begin
        if (need_s) m <= 0;
        if (cc == 4'd5) x <= 0;
        if (cc == 4'd9) n <= n - 16'd1;
        if (cc == 4'd10) lr <= pc1;
      end
      if (wr_z) z <= res == 16'd0;
      if (wr_rd) case (rd)
        3'd0: r0 <= res; 3'd1: r1 <= res; 3'd2: r2 <= res; 3'd3: r3 <= res;
        3'd4: d <= res; 3'd5: e <= res; 3'd6: c <= res; default: p <= res;
      endcase
      if (do_c && fn == SWP && rs != rd) case (rs)
        3'd0: r0 <= ra; 3'd1: r1 <= ra; 3'd2: r2 <= ra; 3'd3: r3 <= ra;
        3'd4: d <= ra; 3'd5: e <= ra; 3'd6: c <= ra; default: p <= ra;
      endcase
      if (wr_sp) case (sp)
        4'd0: t0 <= spv; 4'd1: t1 <= spv; 4'd2: t2 <= spv; 4'd3: t3 <= spv;
        4'd4: cfg <= spv; 4'd5: pins <= spv; 4'd6: role <= spv[1] ? 2'd2 : {1'b0, spv[0]}; 4'd7: n <= spv; 4'd8: f <= spv[0];
        default: ;
      endcase
      if (do_c && fn == HAS) f <= !tx_empty;
      if (do_c && fn == HALT) on <= 0;       // keeps its levels on the wires
      if (stop) begin                        // lets go of everything
        on <= 0; cur_v <= 0; nxt_v <= 0; rep <= 0; oe <= 0; flip <= 0; hold <= 0;
        sampled <= 1; armed <= 0; waiting <= 0; early <= 0;
      end
    end
  end

  assign sig_oe = (oe & ~(od & out)) | {3'd0, hold};
  assign sig_v  = out & ~od & {3'b111, ~hold};
  wire _unused = &{nxt[31:28], nxt[24:22], 1'b0};
`ifdef FORMAL_ENGINE
`include "engine.vh"
`endif
endmodule
