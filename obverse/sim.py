"""Cycle-accurate model. Four engines share one program store in strict
rotation; each has a beat unit that moves and watches wires every cycle.

A beat says what the wires do and who does it. The role register decides
whether this chip performs that part or observes it.
"""
from collections import deque
from . import isa as I

LAT = 3   # cycles from an output register to the synchronised input


class Engine:
    def __init__(self, chip, tid):
        self.chip, self.tid = chip, tid
        self.reset()

    def reset(self):
        self.pc = self.lr = 0
        self.on = False
        self.r = [0] * 8
        self.t = [1] * 4
        self.cfg, self.pins, self.role, self.n = 7, 0x3210, I.M, 0
        self.f = self.m = self.x = self.z = 0
        self.late = 0
        self.tx, self.rx = deque(), deque()
        self.cur = self.nxt = None
        self.time, self.sampled, self.armed, self.wait = 0, True, False, 0
        self.lvl, self.run, self.last = 1, 0, 0
        self.out, self.oe = 0, 0           # per signal
        self.hold = None
        self.sin = self.sprev = 0
        self.snap = 0

    # ---- wires
    def mine(self, act):
        return act & 7 >= 2 and self.role == act >> 3

    def sig(self, v, k):
        return v >> k & 1

    def value(self, act):
        v = act & 7
        w = self.cfg & 15
        if v in (I.VD, I.VND):
            b = self.r[I.D] >> (w if self.cfg & I.MSB else 0) & 1
            if self.cfg & I.NRZI:
                b = self.lvl ^ 1 ^ b
            return b ^ (v == I.VND)
        if v == I.VE:
            return self.r[I.E] >> (w if self.cfg & I.MSB else 0) & 1
        return self.f if v == I.VF else v & 1

    def shift(self, r, b):
        w = (self.cfg & 15) + 1
        if self.cfg & I.MSB:
            self.r[r] = (self.r[r] << 1 | b) & ((1 << w) - 1)
        else:
            self.r[r] = (self.r[r] & ((1 << w) - 1)) >> 1 | b << (w - 1)

    def drive(self, w):
        for k in range(4):
            act = w >> 4 * k & 15
            if act == I.KEEP:
                continue
            if self.mine(act):
                self.out = self.out & ~(1 << k) | self.value(act) << k
                self.oe |= 1 << k
            else:
                self.oe &= ~(1 << k)

    def sample(self, s):
        """Every party, the driver included, takes its data from the wire."""
        w = self.cur
        self.sampled = True
        got_d = counted = False
        for k in range(4):
            act = w >> 4 * k & 15
            v, b = act & 7, self.sig(s, k)
            if act in (I.KEEP, I.Z) or v < 2:
                continue
            od = self.cfg >> 10 + k & 1
            lost = self.mine(act) and od and self.sig(self.out, k) and not b
            if v in (I.V0, I.V1):
                if b != v & 1:
                    self.m = 1
            elif v == I.VF:
                self.f = b
            elif v == I.VE:
                self.shift(I.E, b)
            elif not got_d:
                got_d = True
                b ^= v == I.VND
                raw, b = b, (1 ^ b ^ self.lvl if self.cfg & I.NRZI else b)
                self.lvl = raw
                self.shift(I.D, b)
                if w >> 25 & 1:
                    c, p = self.r[I.C], self.r[I.P]
                    if self.cfg & I.MSB:
                        self.r[I.C] = (c << 1 & 0xffff) ^ (p if (c >> 15 ^ b) & 1 else 0)
                    else:
                        self.r[I.C] = c >> 1 ^ (p if (c ^ b) & 1 else 0)
            if not counted:
                counted = True
                if self.cfg & I.RUNANY:
                    self.run = min(self.run + 1, 15) if b == self.last else 1
                else:
                    self.run = min(self.run + 1, 15) if b else 0
                self.last = b
            if lost and v != I.VF and self.cfg & I.ARB:
                self.role = I.B          # beaten: carry on as a listener
                self.oe = 0
                self.m = 1

    def start(self, t):
        self.cur, self.nxt, self.time = self.nxt, None, t
        self.sampled = not any((self.cur >> 4 * k & 7) >= 2 for k in range(4))
        self.armed, self.wait = False, 0

    def tick(self, sin):
        """One clock of the beat unit."""
        self.sprev, self.sin = self.sin, sin
        cur, nxt = self.cur, self.nxt
        over = True
        if nxt is None and self.cfg & I.STRETCH and self.role == I.B and self.sprev & ~sin & 1 and self.on:
            self.hold = 0                  # the clock fell and we have nothing queued yet
        if cur is not None:
            dur = self.t[cur >> 16 & 3]
            self.time = min(self.time + 1, 0xffff)
            mid = cur >> 21 & 1
            if mid and not self.sampled:
                if self.cfg & I.RESYNC and self.role != I.A and self.time > 1:
                    pass
                if self.time >= (dur >> 1) + LAT:
                    self.sample(self.sin)
            if self.cfg & I.RESYNC and self.role != I.A and self.sin ^ self.sprev and mid:
                if self.time <= dur >> 1:
                    self.time = LAT
                elif self.sampled:
                    self.time = dur + LAT  # an early edge begins the next bit
            over = self.time >= dur
        if nxt is None:
            return
        pace = nxt >> 18 & 7
        if not pace & 4:
            if over and (cur is None or self.sampled or not cur >> 21 & 1):
                if cur is not None and not self.sampled:
                    self.sample(self.sin)
                t = self.time - dur if cur is not None and self.time - dur <= LAT + 1 else 0
                self.start(t)
                self.drive(self.cur)
            return
        k = pace & 3
        act = nxt >> 4 * k & 15
        own = self.mine(act)
        if self.hold == k and act & 1 and over:
            self.hold = None
        if own and not self.armed:
            if not over or (cur is not None and cur >> 21 & 1 and not self.sampled):
                return
            self.armed = True
            self.wait = 0
            self.drive(nxt)
            return
        self.wait = min(self.wait + 1, 0xffff)
        hit = self.sig(self.sin, k) == act & 1 and not (own and self.wait < LAT)
        if not hit and nxt >> 26 & 1 and self.wait >= self.t[3]:
            self.x = 1
            hit = True
        if hit:
            if cur is not None and not self.sampled:
                self.sample(self.sprev)
            self.start(LAT)
            if not own:
                self.drive(self.cur)
                if self.cfg & I.STRETCH and self.role == I.B and k == 0 and not act & 1:
                    self.hold = 0
            self.snap = self.sin

    def pads(self):
        """(value, enable) per signal after open drain and stretching."""
        v = oe = 0
        for k in range(4):
            e, o = self.oe >> k & 1, self.out >> k & 1
            if self.cfg >> 10 + k & 1:
                e, o = e & (o ^ 1), 0
            if self.hold == k:
                e, o = 1, 0
            v |= o << k
            oe |= e << k
        return v, oe

    # ---- instructions
    def quiet(self):
        """No outstanding beat can still change d, e, f, c or the run count."""
        return self.nxt is None and (self.sampled or not self.carries(self.cur))

    @staticmethod
    def carries(w):
        return any((w >> 4 * k & 7) >= I.VD for k in range(4))

    def step(self):
        if not self.on:
            return
        w = self.chip.mem[self.pc]
        nxt = self.pc + 1
        op = w >> 30
        if op == 2:
            if self.nxt is not None:
                return
            if self.cur is not None and self.sampled and not w >> 20 & 1 and w >> 21 & 1 \
                    and self.time > self.t[self.cur >> 16 & 3] + 8 and self.role == I.A:
                self.late += 1
            self.nxt = w
            if w >> 24 & 1:
                self.n = self.n - 1 & 0xffff
                if self.n:
                    nxt = self.pc - (w >> 22 & 3)
            self.pc = nxt
            return
        if op == 3:
            if not self.quiet_wires():
                return
            if self.role == w >> 29 & 1:
                take = self.f
            else:
                a = self._pick(w >> 27 & 3, w >> 25 & 3)
                b = self._pick(w >> 23 & 3, w >> 21 & 3)
                if not a and not b:
                    return
                take = a
            self.pc = w & 0x3ff if take else nxt
            return
        if not w >> 27 + self.role & 1:
            self.pc = nxt
            return
        if op == 1:
            c, tgt = w >> 23 & 15, w & 0x3ff
            name = list(I.COND)[c]
            if name in ('f', 'nf', 'x', 'run') and not self.quiet():
                return
            if name in ('m', 'nm') and not (self.nxt is None and self.sampled):
                return
            take = {'al': 1, 'f': self.f, 'nf': not self.f, 'm': self.m, 'nm': not self.m, 'x': self.x,
                    'z': self.z, 'nz': not self.z, 'run': self.run >= (w >> 16 & 15),
                    'djnz': self.n != 1, 'call': 1, 'ret': 1}[name]
            if name in ('m', 'nm'):
                self.m = 0
            if name == 'x':
                self.x = 0
            if name == 'djnz':
                self.n = self.n - 1 & 0xffff
            if name == 'call':
                self.lr = nxt
            self.pc = (self.lr if name == 'ret' else tgt) if take else nxt
            return
        self.compute(w, nxt)

    def quiet_wires(self):
        return self.nxt is None

    def _pick(self, k, v):
        now = self.sig(self.sin, k)
        return now != self.sig(self.snap, k) if v == 2 else now == v

    def compute(self, w, nxt):
        name = list(I.ALU)[w >> 22 & 31]
        rd, rs, imm = w >> 19 & 7, w >> 16 & 7, w & 0xffff
        uses = {rd, rs} if name not in ('li', 'seti', 'set') else {rd} if name == 'li' else {rs} if name == 'set' else set()
        if name in ('sync', 'halt', 'has') or uses & {I.D, I.E, I.C, I.P} or name in ('set', 'seti') and \
                (imm if name == 'set' else rd | (rs & 1) << 3) not in (7,):
            if not self.quiet():
                return
        a, b = self.r[rd], self.r[rs]
        res = None
        if name in ('mov', 'add', 'sub', 'and', 'or', 'xor', 'shl', 'shr', 'cmp'):
            res = {'mov': b, 'add': a + b, 'sub': a - b, 'and': a & b, 'or': a | b, 'xor': a ^ b,
                   'shl': a << (b & 15), 'shr': a >> (b & 15), 'cmp': a - b}[name] & 0xffff
        elif name in ('li', 'addi', 'andi', 'xori', 'cmpi'):
            res = {'li': imm, 'addi': a + imm, 'andi': a & imm, 'xori': a ^ imm, 'cmpi': a - imm}[name] & 0xffff
        elif name in ('set', 'seti'):
            sp, v = (imm, b) if name == 'set' else (rd | (rs & 1) << 3, imm)
            if sp < 4:
                self.t[sp] = v
            else:
                setattr(self, ('cfg', 'pins', 'role', 'n', 'f')[sp - 4], v & 1 if sp == 8 else v)
        elif name == 'pull':
            if not self.tx:
                return
            self.r[rd] = self.tx.popleft()
        elif name == 'push':
            if len(self.rx) >= self.chip.depth:
                return
            self.rx.append(a)
        elif name == 'has':
            self.f = int(bool(self.tx))
        elif name == 'ld':
            self.r[rd] = self.chip.mem[(b + imm) & 0x3ff] & 0xffff
        elif name == 'st':
            self.chip.mem[(b + imm) & 0x3ff] = a
        elif name == 'halt':
            self.on = False
        if res is not None:
            if name not in ('mov', 'li'):
                self.z = int(res == 0)
            if name not in ('cmp', 'cmpi'):
                self.r[rd] = res
        self.pc = nxt


class Chip:
    """Sixteen pins. step(wires) consumes the wire levels of this cycle."""

    def __init__(self, depth=4):
        self.mem, self.depth = [0] * 1024, depth
        self.eng = [Engine(self, i) for i in range(4)]
        self.s1 = self.s2 = 0xffff
        self.now = 0

    def load(self, prog, base=0):
        assert base == 0
        self.mem[:len(prog.words)] = prog.words

    def go(self, tid, pc, role, pins=0x3210):
        e = self.eng[tid]
        e.reset()
        e.pc, e.role, e.pins, e.on = pc, role, pins, True
        return e

    def pads(self):
        v = oe = 0
        for e in self.eng:
            ev, eo = e.pads()
            for k in range(4):
                if eo >> k & 1:
                    p = e.pins >> 4 * k & 15
                    oe |= 1 << p
                    v |= (ev >> k & 1) << p
        return v, oe

    def step(self, wires):
        self.s2, self.s1, seen = self.s1, wires, self.s2
        slot = self.eng[self.now & 3]
        for e in self.eng:
            e.tick(sum((seen >> (e.pins >> 4 * k & 15) & 1) << k for k in range(4)))
        slot.step()
        self.now += 1


class Bus:
    """Resolved wires with pull-ups; opposite levels driven at once are recorded."""

    def __init__(self, *chips):
        self.chips, self.models, self.cycle, self.fights = chips, [], 0, []
        self.trace = []

    def step(self, ext=None):
        hi = lo = 0
        for c in self.chips:
            v, oe = c.pads()
            hi |= v & oe
            lo |= ~v & oe
        for net, v in (ext or {}).items():
            if v is not None:
                hi, lo = (hi | 1 << net, lo) if v else (hi, lo | 1 << net)
        if hi & lo:
            self.fights.append((self.cycle, hi & lo))
        wires = ~lo & 0xffff
        self.trace.append(wires)
        for c in self.chips:
            c.step(wires)
        self.cycle += 1
        return wires
