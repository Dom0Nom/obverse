"""Cross-check of the agreement checker: change who executes one instruction,
ask the checker, then run the same program on three simulated chips with random
data. A program the checker accepts must never be seen to disagree.

    python tools/mutate.py uart|spi|i2c [part parts]
"""
import collections
import pathlib
import random
import sys
sys.path[:0] = [str(pathlib.Path(__file__).resolve().parent.parent)]
from obverse import isa as I, sim
from obverse.agree import WIRE, Checker, Disagreement, Unsupported
from obverse.asm import Program, assemble

ROOT = pathlib.Path(__file__).resolve().parent.parent


class Logged(sim.Engine):
    def commit(self):
        if any(p[0] == 'pc' for p in self.post):
            w = self.chip.mem[self.pc]
            if w >> 30 >= 2:
                self.said.append((w & WIRE if w >> 30 == 2 else w & 0xffe00000, self.pc))
        super().commit()


def simulate(prog, name, seed, cycles):
    """The wire instructions issued by A, B and M; None while they match."""
    r, chips = random.Random(seed), []
    for role in range(3):
        c = sim.Chip()
        e = c.eng[0] = Logged(c, 0)
        e.said = []
        c.load(prog)
        c.go(0, 0, role)
        chips.append(c)
    a, b, _ = chips
    if name == 'uart':
        a.feed[0].extend([0] + [r.randrange(256) for _ in range(20)])
    elif name == 'spi':
        a.feed[0].extend([r.randrange(256) | r.choice((0, 256)) for _ in range(20)])
        b.feed[0].extend([r.randrange(256) for _ in range(40)])
    else:
        for _ in range(5):
            rd = r.randrange(2)
            a.feed[0].append(0x1a0 | rd if r.random() < .8 else 0x1c0 | rd)
            if a.feed[0][-1] < 0x1c0:
                a.feed[0].extend([0x200] * r.randrange(2) + [0x300] if rd else [r.randrange(256) for _ in range(r.randrange(3))])
            a.feed[0].append(0x400)
        b.feed[0].extend([r.randrange(256) for _ in range(20)])
    bus = sim.Bus(*chips)
    for i in range(cycles):
        bus.step()
        if i % 512 == 511 and (bad := first_difference(chips)):
            return bad
    return first_difference(chips)


def first_difference(chips):
    s = [c.eng[0].said for c in chips]
    for i, t in enumerate(zip(*s)):
        if len({x[0] for x in t}) > 1:
            return i, [x[1] for x in t]
    return None


def main():
    name, part, parts = sys.argv[1], int((sys.argv + [0, 1])[2]), int((sys.argv + [0, 1])[3]) if len(sys.argv) > 3 else 1
    good = assemble((ROOT / f'fw/{name}.obv').read_text(), **({'BIT': 40} if name == 'uart' else {}))
    cycles = {'uart': 6000, 'spi': 6000, 'i2c': 9000}[name]
    assert simulate(good, name, 0, cycles) is None
    count, wrong = collections.Counter(), []
    jobs = [(pc, p) for pc, w in enumerate(good.words) if w >> 30 < 2 for p in range(1, 8) if p != w >> 27 & 7]
    for j, (pc, p) in enumerate(jobs):
        if j % parts != part:
            continue
        words = list(good.words)
        words[pc] = words[pc] & ~(7 << 27) | p << 27
        prog = Program(words, good.labels, good.lines, good.signals, good.agree)
        try:
            Checker(prog, limit=20000).run()
            verdict = 'accepted'
        except Disagreement:
            verdict = 'rejected'
        except Unsupported:
            verdict = 'undecided'
        op = list(I.ALU)[words[pc] >> 22 & 31] if words[pc] >> 30 == 0 else ''
        if op == 'set' and words[pc] & 15 < 4 or op == 'seti' and not words[pc] >> 16 & 1 and words[pc] >> 19 & 7 < 4:
            verdict += ' (a duration: outside what it checks)'
        seen = next((d for s in range(2 if verdict[0] == 'a' else 1) if (d := simulate(prog, name, s, cycles))), None)
        count[verdict, 'differs' if seen else 'same'] += 1
        if verdict == 'accepted' and seen:
            wrong.append((good.lines[pc], format(p, '03b'), [good.lines[x] for x in seen[1]]))
    print(name, f'{part + 1}/{parts}', {f'{a}, simulation {b}': n for (a, b), n in sorted(count.items())})
    for w in wrong:
        print('  CONTRADICTION: line %d, roles %s, seen at lines %s' % w)
    sys.exit(bool(wrong))


if __name__ == '__main__':
    main()
