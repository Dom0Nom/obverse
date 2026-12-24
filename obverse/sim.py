"""Cycle-accurate model of the chip; the RTL is compared with it every clock.

Four engines share one program store in strict rotation (engine t executes in
cycles where now % 4 == t). Each engine has a beat unit that moves and watches
wires in every cycle. A beat says what the wires do and who does it; the role
register decides whether this engine performs that part or observes it.

Style: every value read in a cycle is the registered one. Thread results are
collected in `post` and applied after the beat unit has run.
"""
from collections import deque
from . import isa as I

LAT = 5         # decision -> output flop -> pad flop -> 2 sync flops -> pin select flop
ALU_NAMES, COND_NAMES = list(I.ALU), list(I.COND)
STATE = ('pc lr on cfg pins role n f m x z late cur nxt cnt mcnt sampled armed acnt waiting early '
         'lvl run last out oe flip rep hold sin sprev snap mem2').split()


class Engine:
    def __init__(self, chip, tid):
        self.chip, self.tid = chip, tid
        self.sin = self.sprev = 15
        self.reset()

    def reset(self):
        self.pc = self.lr = 0
        self.on = False
        self.r, self.t = [0] * 8, [0] * 4
        self.cfg, self.pins, self.role, self.n = 0, 0x3210, I.M, 0
        self.f = self.m = self.x = self.z = self.late = 0
        self.tx, self.rx = deque(), deque()
        self.cur = self.nxt = None
        self.cnt = self.mcnt = self.acnt = 0
        self.sampled, self.armed, self.waiting, self.early = True, False, False, False
        self.lvl, self.run, self.last = 1, 0, 0
        self.out = self.oe = self.flip = self.hold = self.snap = 0
        self.rep = 0                # further repeats of the queued beat
        self.mem2 = False           # second slot of a memory instruction
        self.post, self.starting = [], None

    def release(self):
        """The host's stop: lets go of the wires and forgets the queued beats."""
        self.on, self.cur, self.nxt = False, None, None
        self.oe = self.flip = self.hold = self.rep = 0
        self.sampled, self.armed, self.waiting, self.early = True, False, False, False

    # ------------------------------------------------------------ beat unit
    def mine(self, act):
        return act & 7 >= 2 and self.role == act >> 3

    def value(self, act, stuff=0):
        v, top = act & 7, self.cfg & 15 if self.cfg & I.MSB else 0
        if v in (I.VD, I.VND):
            if self.cfg & I.CLOCKED == I.PAIR and self.f:
                return 0                    # the end: both wires low
            b = self.stuffing() if stuff else self.r[I.D] >> top & 1
            if self.cfg & I.NRZI:
                b ^= self.lvl ^ 1
            return b ^ (v == I.VND)
        if v == I.VE:
            return self.r[I.E] >> top & 1
        return self.f if v == I.VF else v & 1

    def stuffing(self):
        """The bit a stuffed beat carries: it breaks the run being counted."""
        return 1 - self.last if self.cfg & I.RUNANY else 0

    def shift(self, r, b):
        w = self.cfg & 15
        if self.cfg & I.MSB:
            self.r[r] = (self.r[r] << 1 | b) & (1 << w + 1) - 1
        else:
            self.r[r] = (self.r[r] & (1 << w + 1) - 1) >> 1 | b << w

    def drive(self, w):
        for k in range(4):
            act = w >> 4 * k & 15
            if act == I.KEEP:
                continue
            self.flip &= ~(1 << k)
            if self.mine(act):
                self.out = self.out & ~(1 << k) | self.value(act, w >> 27 & 1) << k
                self.oe |= 1 << k
                if act & 7 in (I.VD, I.VND, I.VE) and self.cfg & I.HALVES and (act & 7 == I.VE or not self.cfg & I.PAIR):
                    self.out ^= 1 << k
                    self.flip |= 1 << k
            else:
                self.oe &= ~(1 << k)

    def sample(self, s):
        """Every party, the driver included, takes its data from the wire."""
        w, cfg = self.cur, self.cfg
        self.sampled = True
        got_d = got_e = got_f = counted = lost = False      # the lowest signal wins
        pair = {(s >> k ^ w >> 4 * k) & 1 for k in range(4) if w >> 4 * k & 7 in (I.VD, I.VND)}
        level0 = None
        end, last = cfg & I.CLOCKED == I.PAIR and len(pair) == 2, self.last
        for k in range(4):
            act = w >> 4 * k & 15
            v, b = act & 7, s >> k & 1
            if v < 2:
                continue
            if self.mine(act) and cfg >> 10 + k & 1 and self.out >> k & 1 and not b and v != I.VF and not w >> 27 & 1:
                lost = True
            if v in (I.V0, I.V1):
                if b != v & 1:
                    self.m = 1
                if k == 0 and cfg & I.NRZI:
                    level0 = b              # a constant sets the level the next bit refers to
            elif v == I.VF:
                self.f = self.f if got_f else b
                got_f = True
            elif v == I.VE:
                if not got_e and cfg & I.CLOCKED != I.CLOCKED:
                    self.shift(I.E, b)
                got_e = True
            elif not got_d and not end:
                got_d = True
                b ^= v == I.VND
                raw, b = b, (1 ^ b ^ self.lvl if cfg & I.NRZI else b)
                self.lvl = raw
                if w >> 27 & 1:             # only checked: d and c do not see it
                    self.m |= b != self.stuffing()
                    b = int(b)
                else:
                    self.shift(I.D, b)
                if w >> 25 & 1 and not w >> 27 & 1:
                    c, p = self.r[I.C], self.r[I.P]
                    if cfg & I.MSB:
                        self.r[I.C] = (c << 1 & 0xffff) ^ (p if (c >> 15 ^ b) & 1 else 0)
                    else:
                        self.r[I.C] = c >> 1 ^ (p if (c ^ b) & 1 else 0)
            if not counted:
                counted = True
                if cfg & I.RUNANY:
                    self.run = min(self.run + 1, 15) if b == self.last else 1
                else:
                    self.run = min(self.run + 1, 15) if b else 0
                self.last = b
        if level0 is not None and not got_d:
            self.lvl = level0
        if end:
            self.lvl, self.run, self.last = 1, 15, last
        if pair and cfg & I.CLOCKED == I.PAIR:
            self.f = int(end)
        if lost and cfg & I.ARB:
            self.role, self.oe, self.m = I.B, 0, 1      # beaten: carry on as a listener

    def start(self, seen):
        """Begin the queued beat. seen: its first edge was just observed, so it
        began LAT cycles ago; otherwise it begins now."""
        self.cur = self.nxt
        if self.rep:
            self.rep -= 1
        else:
            self.nxt = None
        dur = self.t[self.cur >> 16 & 3]
        self.cnt = max(dur - 1 - (LAT if seen else 0), 0)
        self.mcnt = max((dur >> 1) - 1, 0) if seen else (dur >> 1) + LAT - 1
        self.sampled = not any((self.cur >> 4 * k & 7) >= 2 for k in range(4))
        self.armed = self.waiting = self.early = False

    def tick(self):
        cur, nxt, sin, sprev, cfg = self.cur, self.nxt, self.sin, self.sprev, self.cfg
        over = cur is None or self.cnt == 0
        was_late = over and cur is not None and self.waiting
        mid = cur is not None and cur >> 21 & 1
        unsampled = cur is not None and not self.sampled
        edge = cfg & I.RESYNC and self.role != I.A and mid and (sin ^ sprev) & 1
        mz, settling = self.mcnt == 0, self.acnt > 0
        if self.flip and self.mcnt == LAT:      # the second half of the beat begins
            self.out, self.flip = self.out ^ self.flip, 0
        if self.cnt:
            self.cnt -= 1
        if self.mcnt:
            self.mcnt -= 1
        if self.acnt:
            self.acnt -= 1
        if cfg & I.STRETCH and self.role == I.B and self.on and nxt is None and sprev & ~sin & 1:
            self.hold = 1                   # the clock fell and nothing is queued yet
        if mid and unsampled:
            if edge:                        # an edge in the first half: the bit began here
                dur = self.t[cur >> 16 & 3]
                self.cnt, self.mcnt = max(dur - 1 - LAT, 0), max((dur >> 1) - 1, 0)
            elif mz:
                self.sample(sin)
            return                          # nothing else happens before the sample
        if edge and not over:             # an edge in the second half: the next bit begins
            self.early = over = True
            self.cnt = 0
        if nxt is None:
            if over:
                self.waiting = True
            return
        if not nxt >> 20 & 1:               # self-timed
            if over:
                if unsampled:
                    self.sample(sin)
                early = self.early
                self.start(early)
                self.late |= was_late
                self.drive(self.cur)
            return
        k = nxt >> 18 & 3                   # paced by an edge
        act = nxt >> 4 * k & 15
        own, want = self.mine(act), act & 1
        if k == 0 and want and over:
            self.hold = 0
        if own and not self.armed:
            if over:
                self.armed, self.acnt = True, LAT - 1
                self.waiting, self.mcnt = True, self.t[3]
                self.drive(nxt)
            return
        if over and not self.armed:         # the timeout runs from here, however long the queue was empty
            self.armed, self.waiting, self.mcnt = True, True, self.t[3]
            mz = False
        hit = (sin >> k & 1) == want and not (own and settling)
        if not hit and nxt >> 26 & 1 and self.armed and mz:
            self.x = hit = 1
        if hit:
            if unsampled:
                self.sample(sprev)
            self.start(True)
            if not own:
                self.drive(self.cur)
                if cfg & I.STRETCH and self.role == I.B and k == 0 and not want:
                    self.hold = 1
            self.snap = sin

    def pads(self):
        """(value, enable) per signal after open drain and stretching."""
        od = self.cfg >> 10 & 15
        oe = self.oe & ~(od & self.out) | self.hold
        return self.out & ~od & ~self.hold, oe

    # --------------------------------------------------------- instructions
    def carries(self):
        return self.cur is not None and any((self.cur >> 4 * k & 7) >= I.VD for k in range(4))

    def pending(self, what):
        """An outstanding beat may still change (or need) this value."""
        for w in ([self.nxt] if self.nxt is not None else []) + ([self.cur] if self.cur is not None and not self.sampled else []):
            v = {w >> 4 * k & 7 for k in range(4)}
            d = I.VD in v or I.VND in v
            if {'d': d and not w >> 27 & 1, 'e': I.VE in v, 'f': I.VF in v or d and self.cfg & I.CLOCKED == I.PAIR, 'c': d and w >> 25 & 1 and not w >> 27 & 1}[what]:
                return True
        return False

    def quiet(self):
        """No outstanding beat can still change the role or the run count."""
        return self.nxt is None and (self.sampled or not self.carries())

    def step(self):
        if not self.on:
            return
        post = self.post
        w, nxt = self.chip.mem[self.pc], self.pc + 1 & 0x3ff
        op = w >> 30
        if op == 2:
            if self.nxt is not None:
                return
            post.append(('nxt', w))
            post.append(('rep', max((self.n & 0xff) - 1, 0) if w >> 28 & 1 else 0))
            if w >> 24 & 1:
                post.append(('n', self.n - 1 & 0xffff))
                if self.n != 1:
                    nxt = self.pc - (w >> 22 & 3) & 0x3ff
        elif op == 3:
            if self.nxt is not None:
                return
            if self.role == w >> 29 & 1:
                if self.pending('f'):
                    return
                take = self.f
            else:
                take, b = self._pick(w >> 27 & 3, w >> 25 & 3), self._pick(w >> 23 & 3, w >> 21 & 3)
                if not take and not b:
                    return
            nxt = w & 0x3ff if take else nxt
        elif w >> 27 & 7 != 7 and self.cfg & I.ARB and not self.quiet():
            return                          # who we are is still being decided
        elif not w >> 27 + self.role & 1:
            pass                            # another role's work
        elif op == 1:
            name, tgt = COND_NAMES[w >> 23 & 15], w & 0x3ff
            if name in ('x', 'run') and not self.quiet() or name in ('f', 'nf') and self.pending('f'):
                return
            if name in ('m', 'nm') and not (self.nxt is None and self.sampled):
                return
            take = {'al': 1, 'f': self.f, 'nf': not self.f, 'm': self.m, 'nm': not self.m, 'x': self.x,
                    'z': self.z, 'nz': not self.z, 'run': self.run >= (w >> 16 & 15),
                    'djnz': self.n != 1, 'call': 1, 'ret': 1}[name]
            if name in ('m', 'nm'):
                post.append(('m', 0))
            elif name == 'x':
                post.append(('x', 0))
            elif name == 'djnz':
                post.append(('n', self.n - 1 & 0xffff))
            elif name == 'call':
                post.append(('lr', nxt))
            nxt = (self.lr if name == 'ret' else tgt) if take else nxt
        elif self.compute(w):
            return
        post.append(('pc', nxt))

    def _pick(self, k, v):
        now = self.sin >> k & 1
        return now != self.snap >> k & 1 if v == 2 else now == v

    def compute(self, w):
        """Returns True while the instruction has to be retried."""
        name = ALU_NAMES[w >> 22 & 31]
        rd, rs, imm, post = w >> 19 & 7, w >> 16 & 7, w & 0xffff, self.post
        used = {rd}
        if name not in ('li', 'addi', 'andi', 'xori', 'cmpi', 'pull', 'push'):
            used.add(rs)
        if name in ('set', 'seti'):
            sp = imm & 15 if name == 'set' else rd | (rs & 1) << 3
            used = {rs} if name == 'set' else set()
            if sp < 7 and not self.quiet() or sp == 8 and self.pending('f'):
                return True
        elif name in ('sync', 'halt', 'nop', 'has'):
            used = set()
            if name in ('sync', 'halt') and not self.quiet() or name == 'has' and self.pending('f'):
                return True
        if any(self.pending(k) for k, regs in (('d', {I.D}), ('e', {I.E}), ('c', {I.C, I.P})) if used & regs):
            return True
        a, b = self.r[rd], self.r[rs]
        res = None
        if name in ('mov', 'add', 'sub', 'and', 'or', 'xor', 'shl', 'shr', 'cmp'):
            res = {'mov': b, 'add': a + b, 'sub': a - b, 'and': a & b, 'or': a | b, 'xor': a ^ b,
                   'shl': a << (b & 15), 'shr': a >> (b & 15), 'cmp': a - b}[name] & 0xffff
        elif name == 'not':
            res = b ^ 0xffff
        elif name == 'swp':
            post.append(('r', rs, a))
            res = b
        elif name in ('li', 'addi', 'andi', 'xori', 'cmpi'):
            res = {'li': imm, 'addi': a + imm, 'andi': a & imm, 'xori': a ^ imm, 'cmpi': a - imm}[name] & 0xffff
        elif name in ('set', 'seti'):
            v = b if name == 'set' else imm
            if sp < 4:
                post.append(('t', sp, v))
            elif sp < 9:
                key, mask = (('cfg', 0xffff), ('pins', 0xffff), ('role', 3), ('n', 0xffff), ('f', 1))[sp - 4]
                post.append((key, 2 if key == 'role' and v & 2 else v & mask))
        elif name == 'pull':
            if not self.tx:
                return True
            res = self.tx.popleft()
        elif name == 'push':
            if len(self.rx) >= self.chip.depth:
                return True
            self.rx.append(a)
        elif name == 'has':
            post.append(('f', int(bool(self.tx))))
        elif name in ('ld', 'st'):
            post.append(('mem2', not self.mem2))
            if not self.mem2:
                if name == 'st':
                    self.chip.mem[(b + imm) & 0x3ff] = a
                    self.chip.lowest_store = min(self.chip.lowest_store, (b + imm) & 0x3ff)
                return True
            if name == 'ld':
                res = self.chip.mem[(b + imm) & 0x3ff] & 0xffff
        elif name == 'halt':
            post.append(('on', False))
        if res is not None:
            if name not in ('mov', 'li', 'pull', 'ld', 'not', 'swp'):
                post.append(('z', int(res == 0)))
            if name not in ('cmp', 'cmpi'):
                post.append(('r', rd, res))
        return False

    def commit(self):
        for p in self.post:
            if len(p) == 3:
                getattr(self, p[0])[p[1]] = p[2]
            else:
                setattr(self, p[0], p[1])
        self.post.clear()

    def state(self):
        return {k: getattr(self, k) for k in STATE} | {'r': list(self.r), 't': list(self.t)}


class Chip:
    """Pins 0-7 uio, 8-11 uo (read back internally), 12-15 ui."""

    def __init__(self, depth=16):
        self.mem, self.depth = [0] * 1024, depth
        self.eng = [Engine(self, i) for i in range(4)]
        self.s1 = self.s2 = 0xffff
        self.pad_v = self.pad_oe = 0
        self.fight = 0
        self.lowest_store = 1024
        self.stopping = 0
        self.feed, self.got = [deque() for _ in range(4)], [[] for _ in range(4)]
        self.log = None             # per-cycle record for the RTL replay
        self.level = [0] * 4, [0] * 4   # queue levels at the start of the cycle
        self.now = 0

    def load(self, prog, base=0):
        assert base == 0
        self.mem[:len(prog.words)] = prog.words

    def go(self, tid, pc, role, pins=0x3210):
        e = self.eng[tid]
        e.starting = pc, role, pins         # takes effect in the engine's next slot
        return e

    def stop(self, tid):
        self.stopping |= 1 << tid

    def pads(self):
        return self.pad_v, self.pad_oe

    def step(self, wires):
        """One clock. wires: the levels on the sixteen pins in this cycle."""
        hi = lo = 0
        for e in self.eng:
            v, oe = e.pads()
            for k in range(4):
                if oe >> k & 1:
                    p = 1 << (e.pins >> 4 * k & 15)
                    if v >> k & 1:
                        hi |= p
                    else:
                        lo |= p
        pins = [e.pins for e in self.eng]
        for e in self.eng:
            if e.tid == self.now & 3:
                e.step()
            e.tick()
            e.commit()
        for e, pn in zip(self.eng, pins):
            e.sprev = e.sin
            e.sin = sum((self.s2 >> (pn >> 4 * k & 15) & 1) << k for k in range(4))
        self.s2 = self.s1
        self.s1 = wires & 0xf0ff | (self.pad_v | ~self.pad_oe) & 0x0f00
        self.pad_v, self.pad_oe = hi & ~lo, hi | lo
        self.fight |= bool(hi & lo)
        self.host(wires)
        self.now = self.now + 1 & 0xffff


    def host(self, wires):
        """An ideal host: starts engines, moves one word each way per cycle."""
        ev = dict(wires=wires, go=None, push=None, pop=None, stop=self.stopping)
        e = self.eng[self.now & 3]
        if e.starting:
            (pc, role, pins), e.starting = e.starting, None
            e.reset()
            e.pc, e.role, e.pins, e.on = pc, role, pins, True
            ev['go'] = (e.tid, role, pins, pc)
            self.level[0][e.tid] = self.level[1][e.tid] = 0
            self.stopping &= ~(1 << e.tid)          # a start in the same cycle wins
        for t in range(4):
            if self.stopping >> t & 1:
                self.eng[t].release()
        self.stopping = 0
        i = self.now & 3
        if self.feed[i] and ev['go'] is None and not e.starting and self.level[0][i] < self.depth:
            w = self.feed[i].popleft()
            self.eng[i].tx.append(w)
            ev['push'] = i, w
        if self.level[1][i]:
            self.got[i].append(self.eng[i].rx.popleft())
            ev['pop'] = i
        self.level = [len(e.tx) for e in self.eng], [len(e.rx) for e in self.eng]
        if self.log is not None:
            self.log.append((ev, [e.state() if e.on or e.tid == 0 else None for e in self.eng], self.pad_v, self.pad_oe))


class Bus:
    """Resolved wires with pull-ups; opposite levels driven at once are recorded."""

    def __init__(self, *chips, down=0):
        self.chips, self.cycle, self.fights, self.trace = chips, 0, [], []
        self.down = down                    # wires with a pull-down instead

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
        wires = ~lo & (hi | ~self.down) & 0xffff
        self.trace.append(wires)
        for c in self.chips:
            c.step(wires)
        self.cycle += 1
        return wires
