"""Random programs on all four engines with random wires: nothing here means
anything as a protocol, which is the point."""
import random
import pytest
from util import *
import util
from obverse.asm import Program

ACTS = list(I.ACTIONS.values())
RUNS = int(os.environ.get('RUNS', 8))


def word(r, n):
    k, pred = r.random(), r.choice([7, 7, 7, 1, 2, 4, 3, 6])
    tgt = lambda: r.randrange(n)
    if k < .38:
        acts = [r.choice(ACTS) if r.random() < .6 else 0 for _ in range(4)]
        pace = None
        if r.random() < .45:
            pace = r.randrange(4)
            acts[pace] = r.choice([2, 3, 10, 11])
        return I.beat(acts, r.randrange(4), pace, r.random() < .4, r.choice([None, None, 0, 1, 2]),
                      r.random() < .4, pace is not None and r.random() < .8, r.random() < .2, r.random() < .15)
    if k < .43:
        return I.pick(r.randrange(2), r.randrange(4), r.randrange(3), r.randrange(4), r.randrange(3), tgt())
    if k < .60:
        return I.control(r.choice(list(I.COND)), tgt(), r.randrange(16), pred)
    op = r.choice([o for o in I.ALU if o not in ('halt', 'seti', 'set')] + ['seti', 'set'])
    rd, rs, imm = r.randrange(8), r.randrange(8), r.randrange(65536)
    if op in ('ld', 'st'):
        rs, imm = 3, r.randrange(512, 1024)         # keep the programs themselves intact mostly
        if op == 'st' and r.random() < .7:
            op = 'ld'
    if op in ('set', 'seti'):
        sp = r.choice([0, 1, 2, 3, 4, 4, 5, 6, 7, 8])
        v = {0: r.randrange(1, 60), 1: r.randrange(1, 60), 2: r.randrange(0, 9), 3: r.randrange(1, 90), 5: imm,
             6: r.randrange(3), 7: r.randrange(6), 8: imm, 4: imm}[sp]
        return I.compute('seti', sp & 7, sp >> 3, v, pred) if op == 'seti' or sp < 4 else \
            I.compute('set', 0, rs, sp, pred)
    return I.compute(op, rd, rs, imm, pred)


@pytest.mark.parametrize('seed', range(RUNS))
def test_random_programs(seed):
    r = random.Random(seed)
    n = 120
    words = [I.compute('seti', t, 0, r.randrange(1, 60)) for t in range(4)]
    words += [word(r, n) for _ in range(n - 4)]
    c = Chip()
    c.load(Program(words, {}, [], {}))
    if os.environ.get('RTL'):
        c.log, c.image = [], list(c.mem)
        util.RECORDED.append(c)
    ops, live = set(), 0
    bus, ext = Bus(c), {}
    for i in range(12000):
        if i % 1500 == 0:                           # restart: random programs tend to get stuck
            for t in range(4):
                c.go(t, r.randrange(n), r.randrange(3), r.randrange(65536) & 0x7777 if r.random() < .7 else 0x3210)
                c.feed[t].extend(r.randrange(65536) for _ in range(20))
        if r.random() < .0004:
            c.stop(r.randrange(4))
        if r.random() < .06:
            ext = {k: r.randrange(2) for k in range(16) if r.random() < .5}
        pc = c.eng[c.now & 3].pc
        bus.step(ext)
        if c.lowest_store < n:                      # code changed under a running engine: undefined
            if c.log:
                c.log.pop()
            break
        live += pc != c.eng[c.now - 1 & 3].pc
    assert live > 150 or c.lowest_store < n, live
