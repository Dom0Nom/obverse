"""Draws docs/i2c.svg from a simulated I2C read: one program, three roles."""
import pathlib
import sys
sys.path[:0] = [str(pathlib.Path(__file__).resolve().parent.parent)]
from obverse import isa as I
from obverse.asm import assemble
from obverse.sim import Bus, Chip

ROOT = pathlib.Path(__file__).resolve().parent.parent
A_COL, B_COL, IDLE, INK, SOFT = '#c2410c', '#1d4ed8', '#9ca3af', '#1f2937', '#6b7280'
prog = assemble((ROOT / 'fw/i2c.obv').read_text())
cs = []
for role in (I.A, I.B, I.M):
    c = Chip()
    c.load(prog)
    c.go(0, 0, role)
    cs.append(c)
a, b, m = cs
bus = Bus(*cs)
for _ in range(500):
    bus.step()
b.feed[0].append(0x5a)
a.feed[0].extend([0x1a1, 0x300, 0x400])
row, pushes, seen = [], [], [0, 0, 0]
for i in range(3500):
    w = bus.step()
    low = [[bool(c.pad_oe >> k & 1 and not c.pad_v >> k & 1) for c in (a, b)] for k in (0, 1)]
    row.append((w, low))
    for k, c in enumerate(cs):
        while len(c.got[0]) > seen[k]:
            pushes.append((i, k, c.got[0][seen[k]]))
            seen[k] += 1
edges = [i for i in range(1, len(row)) if (row[i][0] ^ row[i - 1][0]) & 3]
lo, hi = edges[0] - 90, edges[-1] + 420
W, X0 = 1180, 70
sx = (W - X0 - 20) / (hi - lo)
x = lambda i: X0 + (i - lo) * sx
out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} 330" font-family="Helvetica,Arial,sans-serif" font-size="13">',
       f'<rect width="{W}" height="330" fill="#ffffff"/>']
text = lambda px, py, s, col=INK, extra='': out.append(f'<text x="{px:.1f}" y="{py}" fill="{col}" {extra}>{s}</text>')
for k, (name, top) in enumerate((('SCL', 40), ('SDA', 100))):
    text(20, top + 26, name, extra='font-weight="bold"')
    i = lo
    while i < hi:
        key = lambda j: (row[j][0] >> k & 1, *row[j][1][k])
        j = i
        while j < hi and key(j) == key(i):
            j += 1
        v, by_a, by_b = key(i)
        col = A_COL if by_a else B_COL if by_b else IDLE
        y = top + (4 if v else 36)
        out.append(f'<path d="M{x(i):.1f} {y}H{x(j):.1f}" stroke="{col}" stroke-width="{3 if not v else 2}" fill="none"/>')
        if j < hi and (row[j][0] ^ row[i][0]) >> k & 1:
            out.append(f'<path d="M{x(j):.1f} {top + 4}V{top + 36}" stroke="{INK}" stroke-width="1"/>')
        i = j
rises = [i for i in edges if row[i][0] & 1 and not row[i - 1][0] & 1]
names = [*'1010000', 'R', 'ACK', *'01011010', 'NACK']
for i, s in zip(rises, names):
    text(x(i + 28), 92, s, SOFT, 'text-anchor="middle" font-size="11"')
text(x(edges[0]), 26, 'START', SOFT, 'text-anchor="middle" font-size="11"')
text(x(edges[-1]), 26, 'STOP', SOFT, 'text-anchor="middle" font-size="11"')
what = {0x1a1: 'START, address 0x50, read', 0x5a: 'data 0x5A', 0x400: 'STOP'}
for k, (name, col) in enumerate((('A controller', A_COL), ('B target', B_COL), ('M sniffer', SOFT))):
    y = 188 + 34 * k
    out.append(f'<path d="M{X0} {y + 6}H{W - 20}" stroke="#e5e7eb"/>')
    text(20, y, name.split()[0], col, 'font-weight="bold"')
    text(36, y, name.split()[1], col, 'font-size="11"')
    for i, who, v in pushes:
        if who == k:
            last = v == 0x400
            out.append(f'<circle cx="{x(i):.1f}" cy="{y + 6}" r="3.5" fill="{col}"/>')
            text(x(i) - 6 if not last else x(i) + 4, y, f'{v:03X}: {what[v]}' if not last else '400: STOP', INK,
                 f'font-size="12" text-anchor="{"end" if not last else "end"}"')
text(X0, 300, 'Pulled low by', SOFT)
for px, col, s in ((160, A_COL, 'A'), (205, B_COL, 'B'), (250, IDLE, 'nobody (pull-up)')):
    out.append(f'<path d="M{px} 296h18" stroke="{col}" stroke-width="3"/>')
    text(px + 23, 300, s, SOFT)
text(W - 20, 300, 'Dots: the word each party hands to its host. All three run the same 91 instructions.', SOFT, 'text-anchor="end"')
out.append('</svg>')
(ROOT / 'docs/i2c.svg').write_text('\n'.join(out))
print(pushes)
