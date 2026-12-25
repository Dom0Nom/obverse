#!/usr/bin/env python3
"""Write the delays of a finished layout into its netlist.

    delays.py netlist.v corner.sdf slow|fast > timed.v

Icarus needs a quarter of an hour to annotate this design from the SDF file and
ignores setup and hold. So the delays go into the Verilog itself: every wire and
every cell output gets its own `assign #(rise, fall)`. Flip-flops become `timed_ff`,
which stops the simulation when data moves inside its setup or hold window, and the
inputs of the memory are watched in the same way.

slow takes the slowest arc through a cell whatever the other inputs are, and fast
the quickest, so both err on the strict side."""
import re
import sys

MODELS = '''
module timed_ff #(parameter real CR = 0, CF = 0, S1 = 0, S0 = 0, H1 = 0, H0 = 0, RC = 0, RM = 0)
    (output reg Q, input CLK, D, RESET_B);
  realtime td = -1000, tc = -1000, tr = -1000;
  always @(D) begin
    if ($realtime - tc < (D ? H1 : H0)) $fatal(1, "HOLD %m: %.3f ns after the clock", $realtime - tc);
    td = $realtime;
  end
  always @(RESET_B) begin
    if ($realtime > 0 && $realtime - tc < RM) $fatal(1, "REMOVAL %m");
    tr = $realtime;
  end
  always @(posedge CLK or negedge RESET_B)
    if (!RESET_B) Q <= #(CF) 1'b0;
    else begin
      tc = $realtime;
      if (tc - td < (D ? S1 : S0)) $fatal(1, "SETUP %m: %.3f ns before the clock", tc - td);
      if (tr > 0 && tc - tr < RC) $fatal(1, "RECOVERY %m");
      if (D) Q <= #(CR) D; else Q <= #(CF) D;
    end
endmodule

module timed_pin #(parameter real S1 = 0, S0 = 0, H1 = 0, H0 = 0) (input CLK, D, EN);
  realtime td = -1000, tc = -1000;
  reg en = 0;
  always @(D) begin
    if (en && $realtime - tc < (D ? H1 : H0)) $fatal(1, "HOLD %m: %.3f ns after the clock", $realtime - tc);
    td = $realtime;
  end
  always @(posedge CLK) begin
    tc = $realtime; en = EN;
    if (EN && tc - td < (D ? S1 : S0)) $fatal(1, "SETUP %m: %.3f ns before the clock", tc - td);
  end
endmodule
'''


def main(netlist, sdf, corner):
    pick = {'slow': max, 'fast': min}[corner]
    val = lambda t: pick(float(x) for x in t.split(':') if x) if t.strip(':') else None
    wire, arc, check, inst = {}, {}, {}, None
    for line in open(sdf):
        line = line.replace('\\', '')
        if m := re.match(r' *\(INTERCONNECT (\S+) (\S+) \((.*?)\)(?: \((.*?)\))?\)', line):
            wire[m[2]] = val(m[3]), val(m[4] or m[3])
        elif m := re.match(r' *\(INSTANCE ?(\S*)\)', line):
            inst = m[1]
        elif m := re.match(r' *\(IOPATH (\S+) (\S+) \((.*?)\) \((.*?)\)\)', line):
            if m[1] != 'RESET_B':
                d = arc.setdefault((inst, m[2]), ([], []))
                for k in (0, 1):
                    if m[3 + k]: d[k].append(val(m[3 + k]))
        elif m := re.match(r' *\((SETUP|HOLD|RECOVERY|REMOVAL) .*?\((posedge|negedge) (\S+?)\)+ .*\((\S+)\)\)', line):
            check[inst, m[3], m[1], m[2]] = max(float(x) for x in m[4].split(':'))
    assert wire and arc and check, 'nothing read from the SDF file'

    text = open(netlist).read()
    out, last, extra, used = ['`timescale 1ns/1ps\n'], 0, 0, 0
    for m in re.finditer(r'^ (\w+) (\\\S+ |\w+) \(((?:\.|\s).*?)\);\n', text, re.S | re.M):
        cell, name = m[1], m[2].strip().lstrip('\\')
        pre, post, pins = [], [], []
        def delayed(net, pin, back=False):
            """The far end of `net` at this pin, behind the delay of the wire."""
            nonlocal extra, used
            d = wire.get(f'{name}.{pin}')
            if not d: return net
            used += 1
            if max(d) < 0.001: return net
            extra += 1
            pre.append(f' wire w{extra}; assign #({d[0]}, {d[1]}) w{extra} = {net};\n')
            return f'w{extra}'
        def drive(net, pin):
            """A pin that drives `net` after the delay of the cell."""
            nonlocal extra
            if cell.startswith('sg13cmos5l_dfr') or (name, pin) not in arc: return net
            r, f = (pick(x) for x in arc[name, pin])
            extra += 1
            pre.append(f' wire w{extra};\n')
            post.append(f' assign #({r}, {f}) {net} = w{extra};\n')
            return f'w{extra}'
        conn = {}
        for p, e in re.findall(r'\.(\w+)\((.*?)\)(?=,\s|$)', m[3], re.S):
            sink = drive if p in ('X', 'Y', 'Q', 'A_DOUT') else delayed
            e = e.strip()
            if e.startswith('{'):
                bits = [b.strip() + ' ' for b in e[1:-1].split(',')]
                n = len(bits)
                conn[p] = '{' + ', '.join(sink(b, f'{p}[{n - 1 - i}]') if b.strip() else '' for i, b in enumerate(bits)) + '}'
            else:
                conn[p] = sink(e + ' ', p) if e else ''
        limits = lambda pin: ', '.join(f'.{k}({check[name, pin, c, e]})' for k, c, e in (
            ('S1', 'SETUP', 'posedge'), ('S0', 'SETUP', 'negedge'),
            ('H1', 'HOLD', 'posedge'), ('H0', 'HOLD', 'negedge')))
        if cell.startswith('sg13cmos5l_dfr'):
            assert set(conn) == {'CLK', 'D', 'Q', 'RESET_B'}, (cell, name)
            r, f = (pick(x) for x in arc[name, 'Q'])
            cell = (f'timed_ff #(.CR({r}), .CF({f}), {limits("D")}, '
                    f'.RC({check[name, "RESET_B", "RECOVERY", "posedge"]}), .RM({check[name, "RESET_B", "REMOVAL", "posedge"]}))')
        elif cell.startswith('RM_IHP'):
            on = {'A_ADDR': f'{conn["A_MEN"]} && ({conn["A_REN"]} || {conn["A_WEN"]})',
                  'A_DIN': f'{conn["A_MEN"]} && {conn["A_WEN"]}'}
            for p in ('A_REN', 'A_WEN', 'A_ADDR', 'A_DIN'):
                bits = conn[p].strip('{}').split(', ')
                for i, b in enumerate(reversed(bits)):
                    pin = f'{p}[{i}]' if len(bits) > 1 else p
                    post.append(f' timed_pin #({limits(pin)}) at_{p}_{i} (.CLK({conn["A_CLK"]}), .D({b}), .EN({on.get(p, conn["A_MEN"])}));\n')
        out += [text[last:m.start()], *pre, f' {cell} {m[2]} (', ', '.join(f'.{p}({e})' for p, e in conn.items()), ');\n', *post]
        last = m.end()
    ports = sum('.' not in k for k in wire)
    assert used + ports == len(wire), f'{len(wire) - used - ports} wire delays found no pin'
    sys.stdout.write(''.join(out) + text[last:] + MODELS)
    print(f'{used} wires, {len(arc)} cell outputs, {len(check)} limits', file=sys.stderr)


if __name__ == '__main__':
    main(*sys.argv[1:])
