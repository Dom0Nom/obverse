"""Obverse instruction encodings: the single source for assembler and model.

[31:30] 0 compute, 1 control, 2 beat, 3 pick.
"""
A, B, M = 0, 1, 2                       # roles
KEEP, Z = 0, 1                          # signal actions without an owner
V0, V1, VD, VND, VF, VE = 2, 3, 4, 5, 6, 7   # low three bits; bit 3 = owner B
ACTIONS = {'keep': KEEP, 'z': Z}
for o, name in enumerate('ab'):
    for v, s in ((V0, '0'), (V1, '1'), (VD, 'd'), (VND, '~d'), (VF, 'f'), (VE, 'e')):
        ACTIONS[name + s] = v | o << 3
REGS = {n: i for i, n in enumerate(['r0', 'r1', 'r2', 'r3', 'd', 'e', 'c', 'p'])}
D, E, C, P = 4, 5, 6, 7
SPECIAL = {n: i for i, n in enumerate(['t0', 't1', 't2', 't3', 'cfg', 'pins', 'role', 'n', 'f'])}
ALU = {n: i for i, n in enumerate(
    ['mov', 'add', 'sub', 'and', 'or', 'xor', 'shl', 'shr', 'cmp', 'li', 'addi', 'andi', 'xori',
     'cmpi', 'set', 'seti', 'pull', 'push', 'ld', 'st', 'sync', 'halt', 'nop', 'has', 'swp', 'not'])}
COND = {n: i for i, n in enumerate(['al', 'f', 'nf', 'm', 'nm', 'x', 'z', 'nz', 'run', 'djnz', 'call', 'ret'])}
# cfg: [3:0] width-1, [4] msb first, [5] nrzi, [6] stretch, [7] arbitrate,
#      [8] resync, [9] run counts equal bits (else ones), [13:10] open drain,
#      [14] pair: d and ~d on two signals, both low means the end,
#      [15] halves: d, ~d and e are sent inverted in the first half (Manchester),
#      [15:14] both: only e is, and it is not sampled: a clock for the data beside it
MSB, NRZI, STRETCH, ARB, RESYNC, RUNANY = 1 << 4, 1 << 5, 1 << 6, 1 << 7, 1 << 8, 1 << 9
PAIR, HALVES = 1 << 14, 1 << 15
CLOCKED = PAIR | HALVES                 # e is a clock: every beat drives ~e, then e; e is not sampled


def beat(acts, t, pace=None, mid=0, back=None, crc=0, to=0, stuff=0, rep=0):
    w = 2 << 30
    for i, a in enumerate(acts):
        w |= a << (4 * i)
    w |= t << 16 | (0 if pace is None else 4 | pace) << 18 | mid << 21
    w |= (0 if back is None else 4 | back) << 22 | crc << 25 | to << 26 | stuff << 27 | rep << 28
    return w


def compute(op, rd=0, rs=0, imm=0, pred=7):
    return ALU[op] << 22 | pred << 27 | rd << 19 | rs << 16 | imm & 0xffff


def control(cond, target=0, k=0, pred=7):
    return 1 << 30 | pred << 27 | COND[cond] << 23 | k << 16 | target


def pick(owner, sa, va, sb, vb, target):
    """va/vb: 0, 1 or 2 (any change). Taken when A matches."""
    return 3 << 30 | owner << 29 | sa << 27 | va << 25 | sb << 23 | vb << 21 | target
