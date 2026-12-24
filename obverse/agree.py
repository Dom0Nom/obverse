"""Agreement checker: do all roles of a program always say the same thing?

Runs the program as A, B and M side by side on symbolic data. Between two wire
instructions each role computes alone. At every wire instruction all three must
have arrived at the same one, for every value either side could hold. Otherwise
one party would be sending while the other expects something else.

A register is sixteen bit terms: 0, 1 or a symbol (even numbers from 2 on; the
odd number after it is its opposite). A bit that crosses the wire
gives its symbol to everyone who sampled it, and that is the only way a private
value becomes common. Branching on a symbol splits the search and substitutes
the learned value everywhere, so a role that has not seen the symbol cannot
follow and the disagreement is found.

What this does not cover: whether every role is ready in time, and wires that
are damaged on the way (docs/verification.md).
"""
import sys
from . import isa as I

ALU, COND = list(I.ALU), list(I.COND)
WIRE = 0x003fffff | 1 << 25 | 3 << 27 | 3 << 30       # beat bits all roles must share


class Disagreement(Exception):
    pass


class Stuck(Disagreement):
    pass


class Unsupported(Exception):
    pass


def const(v):
    return tuple(v >> i & 1 for i in range(16))


def number(t):
    return sum(b << i for i, b in enumerate(t)) if all(b < 2 for b in t) else None


class Role:
    __slots__ = 'name pc lr role r n f z cfg end'.split()

    def key(self):
        return self.pc, self.lr, self.role, tuple(self.r), self.n, self.f, self.z, self.cfg, self.end

    def copy(self):
        o = Role()
        for k in self.__slots__:
            setattr(o, k, getattr(self, k))
        o.r = list(self.r)
        return o


class World:
    """One path: the three roles plus what has been learned on it."""

    def __init__(self, roles):
        self.roles, self.known, self.next, self.memo, self.trace = roles, {}, 2, {}, ()
        self.epoch, self.ended, self.open = 0, False, None

    def copy(self):
        w = World([r.copy() for r in self.roles])
        w.known, w.next, w.memo, w.trace, w.epoch = dict(self.known), self.next, dict(self.memo), self.trace, self.epoch
        w.ended, w.open = self.ended, self.open
        return w

    def fresh(self, n=16):
        self.next += 2 * n
        return tuple(range(self.next - 2 * n, self.next, 2))

    def opaque(self, *key):
        if key not in self.memo:
            self.memo[key] = self.fresh()
        return self.memo[key]

    def subst(self, m):
        """Learns bit values. Results computed earlier from those bits are
        re-evaluated, so roles that compute before and after still agree."""
        m = {k & ~1: v ^ (k & 1) for k, v in m.items()}
        while m:
            def g(t):
                return (m[t & ~1] ^ (t & 1) if t & ~1 in m else t) if isinstance(t, int) and not isinstance(t, bool) else \
                    tuple(map(g, t)) if isinstance(t, tuple) else t
            for r in self.roles:
                r.r, r.f, r.z = [g(t) for t in r.r], g(r.f), g(r.z)
            self.known = {k if k[0] != 'z' else ('z', g(k[1])): v for k, v in self.known.items()}
            old, self.memo, more = self.memo, {}, {}
            for (op, *args), res in old.items():
                args, res = [x if op == 'crc' and i == 3 else g(x) for i, x in enumerate(args)], g(res)
                val = self.fold(op, args)
                if val is None and (op, *args) in self.memo:
                    val = self.memo[(op, *args)]
                if val is None:
                    self.memo[(op, *args)] = res
                    continue
                for x, y in zip(res, val):
                    if x != y:
                        x, y = max(x, y), min(x, y)
                        if x > 1:
                            more[x & ~1] = y ^ (x & 1)
            m = more

    @staticmethod
    def fold(op, args):
        if op in ('and', 'or', 'xor'):
            x, y = sorted(args)
            if y < 2:
                return ({'and': x & y, 'or': x | y, 'xor': x ^ y}[op],)
            if x < 2 and (op, x) in (('and', 1), ('or', 0), ('xor', 0)):
                return (y,)
            if x < 2 and op != 'xor':
                return (x,)
            if x == y ^ 1:
                return (0 if op == 'and' else 1,)
            if op == 'xor' and x < 2:
                return (y ^ x,)
            return (0 if op == 'xor' else x,) if x == y else None
        if op in ('add', 'sub', 'shl', 'shr'):
            x, y = number(args[0]), number(args[1])
            if x is not None and y is not None:
                return const({'add': x + y, 'sub': x - y, 'shl': x << (y & 15), 'shr': x >> (y & 15)}[op] & 0xffff)
        return None

    def canonical(self, live, coarse=0):
        """Renames symbols by first use so that equal situations compare equal.
        Values that can no longer reach a branch or the wire are dropped."""
        for r in self.roles:
            keep = 0 if r.end else live[r.role][r.pc]
            r.r = [t if keep >> k & 1 else const(0) for k, t in enumerate(r.r)]
            r.f = r.f if keep >> 8 & 1 else 0
            r.z = r.z if keep >> 9 & 1 else const(0)
            r.lr = r.lr if keep >> 10 & 1 else 0
        if coarse and not any(r.end for r in self.roles):
            # A bit that several roles hold in the same place can only lead them
            # the same way: forget its value, keep that they share it.
            for k in range(8):
                if k in (I.E, I.P):
                    continue
                left = [r for r in self.roles if live[r.role][r.pc] >> k & 1]
                while left and coarse > 1:
                    same = [r for r in left if r.r[k] == left[0].r[k]]
                    left = [r for r in left if r not in same]
                    if len(same) > 1:
                        t = self.fresh()
                        for r in same:
                            r.r[k] = t
                shared = [r for r in self.roles if live[r.role][r.pc] >> k & 1]
                if len(shared) == 3 and shared[0].r[k] == shared[1].r[k] == shared[2].r[k]:
                    t = self.fresh()
                    for r in shared:
                        r.r[k] = t
                elif len(shared) == 3:
                    new = self.fresh()
                    common = [x == y == z > 1 for x, y, z in zip(*(r.r[k] for r in shared))]
                    for r in shared:
                        r.r[k] = tuple(n if c else t for n, c, t in zip(new, common, r.r[k]))
        m = {0: 0}
        g = lambda b: b if b < 2 else m.setdefault(b & ~1, 2 * len(m)) | b & 1
        for r in self.roles:
            r.r = [tuple(map(g, t)) for t in r.r]
            r.f, r.z = g(r.f), tuple(map(g, r.z))
        self.next, self.memo, self.known = 2 * len(m), {}, {}
        return (self.ended, self.open) + tuple(r.key() for r in self.roles)


def liveness(words):
    """Per role and pc, the values (r0-r7, f, z, lr) that may still influence a
    branch or the wire. Load addresses do not count: a loaded word is private."""
    F, Z, LR = 1 << 8, 1 << 9, 1 << 10
    n = len(words)
    returns = [i + 1 for i, w in enumerate(words) if w >> 30 == 1 and COND[w >> 23 & 15] == 'call']
    # does the program ever switch arbitration on?
    arb = any(w >> 30 == 0 and (ALU[w >> 22 & 31] == 'set' and w & 15 == 4 or
                                ALU[w >> 22 & 31] == 'seti' and w >> 16 & 1 == 0 and w >> 19 & 7 == 4 and w & I.ARB)
              for w in words if (w >> 22 & 31) < len(ALU))
    lives = [[0] * (n + 1) for _ in range(3)]
    changed = True
    while changed:
        changed = False
        for pc, role in ((pc, role) for pc in range(n - 1, -1, -1) for role in range(3)):
            w, live = words[pc], lives[role]
            op, nxt = w >> 30, live[pc + 1]
            if op < 2 and not w >> 27 + role & 1:
                if nxt != live[pc]:
                    live[pc], changed = nxt, True
                continue
            if op == 2:
                after = nxt | (live[max(pc - (w >> 22 & 3), 0)] if w >> 24 & 1 else 0)
                if role == I.A and arb:         # it may lose arbitration here
                    after |= lives[I.B][pc + 1] | (lives[I.B][max(pc - (w >> 22 & 3), 0)] if w >> 24 & 1 else 0)
                new = after
                for k in range(4):
                    v = w >> 4 * k & 7 if w >> 4 * k + 3 & 1 == role else 0
                    new |= {I.VD: 1 << I.D, I.VND: 1 << I.D, I.VF: F, I.VE: 1 << I.E}.get(v, 0)
                if w >> 25 & 1 and after >> I.C & 1:
                    new |= 1 << I.P
            elif op == 3:
                new = nxt | live[w & 0x3ff] | (F if w >> 29 & 1 == role else 0)
            elif op == 1:
                c = COND[w >> 23 & 15]
                always = c in ('al', 'call', 'ret') and w >> 27 & 7 == 7
                new = 0 if always else nxt
                if c == 'ret':
                    for r in returns:
                        new |= live[r]
                    new |= LR
                else:
                    new |= live[w & 0x3ff] & ~(LR if c == 'call' else 0)
                new |= {'f': F, 'nf': F, 'z': Z, 'nz': Z}.get(c, 0)
            else:
                name = ALU[w >> 22 & 31]
                rd_, rs_ = w >> 19 & 7, w >> 16 & 7
                rd, rs = 1 << rd_, 1 << rs_
                new, use, kill = nxt, 0, 0
                if name in ('mov', 'li', 'pull', 'ld', 'not'):
                    kill, use = rd, rs if name in ('mov', 'not') else 0
                elif name == 'swp':
                    kill = 0
                    new |= (rs if nxt & rd else 0) | (rd if nxt & rs else 0)
                elif name in ('add', 'sub', 'and', 'or', 'xor', 'shl', 'shr', 'addi', 'andi', 'xori'):
                    kill, use = rd | Z, rd | (0 if name.endswith('i') else rs)
                elif name in ('cmp', 'cmpi'):
                    kill, use = Z, rd | (rs if name == 'cmp' else 0)
                elif name == 'has' or name == 'seti' and w >> 16 & 1 and w >> 19 & 7 == 0:
                    kill = F
                elif name == 'set':
                    new |= rs                   # may set f, cfg, role or n
                if name in ('set', 'seti') and (w & 15 if name == 'set' else rd_ | (rs_ & 1) << 3) == 6:
                    new |= lives[0][pc + 1] | lives[1][pc + 1] | lives[2][pc + 1]
                if nxt & kill:
                    new = new & ~kill | use
            if new != live[pc]:
                live[pc], changed = new, True
    return lives


class Checker:
    def __init__(self, prog, entry=0, stop=(), assume=(), limit=400000, coarse=0):
        self.p, self.entry, self.stop, self.assume, self.limit = prog, entry, set(stop), dict(assume), limit
        self.states, self.coarse = 0, coarse
        self.visited = set()
        self.live = liveness(prog.words)

    # ---- solo execution
    def split(self, w, i, cond):
        """cond: a bit term, ('z', bits) or any shared key. Yields (world, truth)."""
        if isinstance(cond, int):
            if cond < 2:
                yield w, bool(cond)
                return
            for v in (0, 1):
                o = w.copy()
                o.subst({cond: v})
                yield o, bool(v)
            return
        if cond[0] == 'z':
            bits = cond[1]
            if 1 in bits:
                yield w, False
                return
            sy = sorted({b for b in bits if b > 1})
            if any(b ^ 1 in sy for b in sy):
                yield w, False
                return
            if not sy:
                yield w, True
                return
            if cond in w.known:
                yield w, w.known[cond]
                return
            o = w.copy()
            o.subst({b: 0 for b in sy})
            yield o, True
            o = w.copy()
            o.subst({sy[0]: 1}) if len(sy) == 1 else o.known.__setitem__(cond, False)
            yield o, False
            return
        if cond in w.known:
            yield w, w.known[cond]
            return
        for v in (False, True):
            o = w.copy()
            o.known[cond] = v
            yield o, v

    def solo(self, w, i):
        """Runs role i to its next wire instruction; yields worlds."""
        todo = [(w, 0)]
        while todo:
            w, n = todo.pop()
            r = w.roles[i]
            if r.end or (r.pc in self.stop and n):
                r.end = True
                yield w
                continue
            if r.pc >= len(self.p.words):
                raise Unsupported(f'role {r.name} runs past the end of the program')
            word = self.p.words[r.pc]
            op = word >> 30
            if op >= 2:
                yield w
                continue
            if n > 20000:
                raise Disagreement(self.report(w, f'role {r.name} can compute forever without touching the wire'))
            self.visited.add((r.pc, r.role))
            todo += [(x, n + 1) for x in self.instr(w, i, word)]

    @staticmethod
    def waits(beat, word, cfg):
        """Does this instruction need something that beat has yet to sample?"""
        v = {beat >> 4 * k & 7 for k in range(4)}
        data = bool(v & {I.VD, I.VND})
        d, e = data and not beat >> 27 & 1, I.VE in v
        f, c = I.VF in v or data and cfg & I.CLOCKED == I.PAIR, d and beat >> 25 & 1
        carries, any_ = data or e or I.VF in v, any(x >= 2 for x in v)
        if word >> 30 == 1:
            n = COND[word >> 23 & 15]
            return n in ('m', 'nm') and any_ or n in ('x', 'run') and carries or n in ('f', 'nf') and f
        n, rd, rs = ALU[word >> 22 & 31], word >> 19 & 7, word >> 16 & 7
        used = set() if n in ('set', 'seti', 'sync', 'halt', 'nop', 'has') else {rd}
        if n not in ('li', 'addi', 'andi', 'xori', 'cmpi', 'pull', 'push', 'seti', 'sync', 'halt', 'nop', 'has'):
            used.add(rs)
        sp = word & 15 if n == 'set' else rd | (rs & 1) << 3 if n == 'seti' else 7
        return n in ('sync', 'halt') and carries or sp < 7 and carries or (sp == 8 or n == 'has') and f or \
            d and I.D in used or e and I.E in used or c and bool(used & {I.C, I.P})

    def instr(self, w, i, word):
        r = w.roles[i]
        nxt = r.pc + 1
        if not word >> 27 + r.role & 1:
            r.pc = nxt
            return [w]
        if w.open is not None and self.waits(w.open, word, r.cfg):
            raise Stuck(self.report(w, f'line {self.p.lines[r.pc]} waits for a beat that is sampled only when '
                                       'the next one starts (add mid, or move it after the next beat)'))
        if word >> 30 == 1:
            c, tgt = COND[word >> 23 & 15], word & 0x3ff
            if c in ('al', 'call', 'ret'):
                if c == 'call':
                    r.lr = nxt
                r.pc = r.lr if c == 'ret' else tgt
                return [w]
            if c == 'djnz':
                if r.n is None:
                    raise Unsupported('djnz with a count that is not constant')
                r.n = r.n - 1 & 0xffff
                r.pc = tgt if r.n else nxt
                return [w]
            neg = c in ('nf', 'nm', 'nz')
            cond = {'f': r.f, 'z': ('z', r.z), 'm': ('m', w.epoch), 'x': ('x', w.epoch),
                    'run': 1 if w.ended else ('run', w.epoch, word >> 16 & 15)}[c[1:] if neg else c]
            out = []
            for o, v in self.split(w, i, cond):
                o.roles[i].pc = tgt if v != neg else nxt
                out.append(o)
            return out
        name = ALU[word >> 22 & 31]
        rd, rs, imm = word >> 19 & 7, word >> 16 & 7, word & 0xffff
        a, b = r.r[rd], r.r[rs]
        if name in ('li', 'addi', 'andi', 'xori', 'cmpi'):
            b, name = const(imm), {'li': 'mov', 'addi': 'add', 'andi': 'and', 'xori': 'xor', 'cmpi': 'cmp'}[name]
        res = None
        if name in ('mov', 'swp'):
            res = b
            if name == 'swp':
                r.r[rs] = a
        elif name == 'not':
            res = tuple(self.bit(w, 'xor', x, 1) for x in b)
        elif name in ('and', 'or', 'xor'):
            res = tuple(self.bit(w, name, x, y) for x, y in zip(a, b))
        elif name in ('add', 'sub', 'cmp', 'shl', 'shr'):
            res = self.arith(w, name, a, b)
        elif name in ('pull', 'ld'):
            res = w.fresh()                 # only this role knows it
        elif name == 'has':
            r.f = w.fresh(1)[0]
        elif name == 'halt':
            r.end = True
        elif name in ('set', 'seti'):
            sp, v = (imm, b) if name == 'set' else (rd | (rs & 1) << 3, const(imm))
            if sp == 8:
                r.f = v[0]
            elif sp in (4, 6, 7):
                k = number(v[:2] if sp == 6 else v)
                if k is None:
                    raise Unsupported(f'line {self.p.lines[r.pc]}: cfg, role and n must be constants')
                setattr(r, {4: 'cfg', 6: 'role', 7: 'n'}[sp], k if sp != 6 else 2 if k & 2 else k & 1)
        if res is not None:
            if name not in ('mov', 'pull', 'ld', 'swp', 'not'):
                # a - b is zero exactly when a ^ b is
                r.z = tuple(self.bit(w, 'xor', x, y) for x, y in zip(a, b)) if name in ('cmp', 'sub') else res
            if name != 'cmp':
                r.r[rd] = res
        r.pc = nxt
        return [w]

    def bit(self, w, op, x, y):
        if x > 1 and y <= 1:
            x, y = y, x
        if x <= 1 and y <= 1:
            return {'and': x & y, 'or': x | y, 'xor': x ^ y}[op]
        if x <= 1:
            if op == 'xor':
                return y ^ x
            return {('and', 0): 0, ('and', 1): y, ('or', 0): y, ('or', 1): 1}[op, x]
        if x == y:
            return 0 if op == 'xor' else x
        if x == y ^ 1:
            return 0 if op == 'and' else 1
        return w.opaque(op, min(x, y), max(x, y))[0]

    def arith(self, w, op, a, b):
        x, y = number(a), number(b)
        if op in ('shl', 'shr') and y is not None:
            k = y & 15
            return ((0,) * k + a)[:16] if op == 'shl' else a[k:] + (0,) * k
        if x is not None and y is not None:
            return const({'add': x + y, 'sub': x - y, 'cmp': x - y, 'shl': x << (y & 15), 'shr': x >> (y & 15)}[op] & 0xffff)
        if op == 'add':
            if a == b:
                return (0,) + a[:15]
            if 0 in (x, y):
                return b if x == 0 else a
            if all(p == 0 or q == 0 for p, q in zip(a, b)):
                return tuple(p or q for p, q in zip(a, b))
        if op in ('sub', 'cmp') and a == b:
            return const(0)
        if op == 'cmp':
            op = 'sub'
        return w.opaque(op, *(sorted((a, b)) if op == 'add' else (a, b)))

    # ---- the wire
    def wire(self, w):
        live = [r for r in w.roles if not r.end]
        words = {r.pc: self.p.words[r.pc] for r in live}
        if len(live) < 3 and live:
            who = ', '.join(r.name for r in w.roles if r.end)
            raise Disagreement(self.report(w, f'role {who} has finished while the others go on'))
        same = {v & WIRE if v >> 30 == 2 else v & 0xffe00000 for v in words.values()}
        if len(same) > 1:
            raise Disagreement(self.report(w, 'the roles expect different things on the wire'))
        for r in live:
            self.visited.add((r.pc, r.role))
        word = next(iter(words.values()))
        w.trace = w.trace[-11:] + (tuple(self.p.lines[r.pc] for r in w.roles),)
        w.epoch, w.ended = w.epoch + 1, False
        if word >> 30 == 2:
            w.open = None if word >> 21 & 1 else word
        if word >> 30 == 3:
            return self.wire_pick(w, word)
        worlds, times = [w], 1
        if word >> 28 & 1:
            if len({r.n for r in live}) > 1 or live[0].n is None:
                raise Disagreement(self.report(w, 'the roles repeat a beat a different number of times'))
            times = max(live[0].n & 0xff, 1)
        pcs = [r.pc for r in w.roles]
        for i in range(times):
            if i:
                for x in worlds:
                    for r, pc in zip(x.roles, pcs):
                        r.pc = pc
            worlds = [o for x in worlds for o in self.wire_once(x, word)]
        return worlds

    def wire_once(self, w, word):
        if w.roles[0].cfg & I.CLOCKED == I.PAIR and any(word >> 4 * k & 7 in (I.VD, I.VND) for k in range(4)):
            return self.wire_pair(w, word)
        return self.wire_beat(w, word)

    def wire_pair(self, w, word):
        """A bit, or the end if the sender has set f. The wires tell everyone which."""
        act = next(word >> 4 * k & 15 for k in range(4) if word >> 4 * k & 7 in (I.VD, I.VND))
        own = [r for r in w.roles if r.role == act >> 3]
        out = []
        for o, end in self.split(w, 0, own[0].f if own else ('end', w.epoch)):
            out += self.wire_beat(o, word, end)
            for r in o.roles:
                r.f = int(end)
            o.ended = end
        return out

    def wire_pick(self, w, word):
        own = [r for r in w.roles if r.role == word >> 29 & 1]
        cond = own[0].f if own else ('pick', w.epoch)
        out = []
        for o, v in self.split(w, 0, cond):
            for r in o.roles:
                r.pc = self.p.words[r.pc] & 0x3ff if v else r.pc + 1
            out.append(o)
        return out

    def wire_beat(self, w, word, end=False):
        acts = [word >> 4 * k & 15 for k in range(4)]
        sent, contest, stuff = {}, None, word >> 27 & 1
        for k, a in reversed(list(enumerate(acts))):
            v = a & 7
            if v < I.VD:
                continue
            if v == I.VE and w.roles[0].cfg & I.CLOCKED == I.CLOCKED:
                raise Unsupported('a self-running clock has no counterpart to agree with')
            what = {I.VD: 'd', I.VND: 'd', I.VF: 'f', I.VE: 'e'}[v]
            own = [r for r in w.roles if r.role == a >> 3]
            if not own:                     # some other node on the bus
                sent[what] = w.fresh(1)[0]
            elif what == 'f':
                sent[what] = own[0].f
            else:
                o = own[0]
                sent[what] = o.r[I.D if what == 'd' else I.E][o.cfg & 15 if o.cfg & I.MSB else 0]
                if o.cfg & I.ARB and not stuff:
                    contest = o.name
        for r in w.roles:
            if 'd' in sent and not end and not stuff:
                d, b = r.r[I.D], sent['d']
                r.r[I.D] = self.shift(d, b, r.cfg)
                if word >> 25 & 1:
                    r.r[I.C] = w.opaque('crc', r.r[I.C], r.r[I.P], b, r.cfg & I.MSB)
            if 'e' in sent:
                r.r[I.E] = self.shift(r.r[I.E], sent['e'], r.cfg)
            if 'f' in sent:
                r.f = sent['f']
            wd = self.p.words[r.pc]
            back = False
            if wd >> 24 & 1:
                if r.n is None:
                    raise Unsupported('loop with a count that is not constant')
                r.n = r.n - 1 & 0xffff
                back = r.n != 0
            r.pc = r.pc - (wd >> 22 & 3) if back else r.pc + 1
        out = [w]
        if contest is not None and sent['d'] != 0:
            # a sent 1 may be beaten by another node: everyone then holds a 0
            o = w.copy()
            loser = next(r for r in o.roles if r.name == contest)
            loser.role = I.B
            for r in o.roles:
                top = r.cfg & 15
                d = list(r.r[I.D])
                d[0 if r.cfg & I.MSB else top] = 0
                r.r[I.D] = tuple(d)
            out.append(o)
        return out

    @staticmethod
    def shift(t, b, cfg):
        n = (cfg & 15) + 1
        t = t[:n]
        return ((b,) + t[:n - 1] if cfg & I.MSB else t[1:] + (b,)) + (0,) * (16 - n)

    # ---- search
    def report(self, w, text):
        L = self.p.lines
        at = ', '.join(f'{r.name} ' + ('finished' if r.end else f'at line {L[r.pc]}') for r in w.roles)
        path = ' '.join(str(t[0]) if len(set(t)) == 1 else '/'.join(map(str, t)) for t in w.trace)
        return f'{text}: {at}\n  last wire instructions (line): {path}'

    def run(self):
        roles = []
        for i, nm in enumerate('ABM'):
            r = Role()
            r.name, r.pc, r.lr, r.role, r.n, r.f, r.cfg, r.end = nm, self.entry, 0, i, 0, 0, 0, False
            r.r, r.z = [const(0)] * 8, const(1)
            roles.append(r)
        w = World(roles)
        if self.entry:                      # keep the constants the start-up code sets
            for r in roles:
                r.pc, r.role = 0, I.B
            w = next(self.solo(w, 0))
            for i in (1, 2):
                w = next(self.solo(w, i))
            for i, r in enumerate(w.roles):
                r.pc, r.role, r.end = self.entry, i, False
                r.r = [w.fresh() if k not in (I.P,) else t for k, t in enumerate(r.r)]
                r.f = w.fresh(1)[0]
                for reg, v in self.assume.items():
                    r.r[I.REGS[reg]] = const(v)
        seen, todo = set(), [w]
        while todo:
            w = todo.pop()
            key = w.canonical(self.live, self.coarse)
            if key in seen:
                continue
            seen.add(key)
            self.states = len(seen)
            if self.states > self.limit:
                raise Unsupported(f'more than {self.limit} states')
            group = [w]
            for i in range(3):
                group = [o for g in group for o in self.solo(g, i)]
            for g in group:
                if not all(r.end for r in g.roles):
                    todo += self.wire(g)
        return self


def check(prog):
    a = prog.agree or {}
    if a == 'none':
        return None
    first = None                            # any way of looking that finds no problem is a proof
    for coarse, limit in (2, 16000), (1, 150000), (0, 20000):
        try:
            return Checker(prog, **dict(a, coarse=coarse, limit=limit)).run()
        except Disagreement as e:
            first = first or e
            if coarse == 0:
                raise
        except Unsupported as e:
            last = e
    raise first or last


def main():
    from .asm import assemble
    bad = 0
    for f in sys.argv[1:]:
        p = assemble(open(f).read())
        try:
            c = check(p)
            if c is None:
                print(f'{f}: not a conversation, nothing to agree on')
                continue
            dead = [p.lines[pc] for pc in range(len(p.words)) if not any((pc, r) in c.visited for r in range(3))]
            print(f'{f}: all roles agree on every path ({c.states} situations)' +
                  (f'; lines not reached: {dead}' if dead else ''))
        except (Disagreement, Unsupported) as e:
            bad = 1
            print(f'{f}: {type(e).__name__}: {e}')
    sys.exit(bad)


if __name__ == '__main__':
    main()
