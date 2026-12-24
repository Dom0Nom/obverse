"""MDIO management interface, IEEE 802.3 clause 22.2.4 (frame) and 22.3.4
(timing): the PHY samples MDIO on the rising edge of MDC; the station's data
is stable 10 ns before and after it; the PHY changes its data 0 to 300 ns
after a rising edge. MDC is at most 2.5 MHz. Frame: 32 ones, 01, 10 for a read
or 01 for a write, 5 address and 5 register bits, turnaround (z0 or 10), 16
data bits, most significant first."""
from ..clock import CLOCK_HZ

NS = 1e9 / CLOCK_HZ


class Phy:
    """A PHY with 32 registers that also checks the station's timing."""

    def __init__(self, mdc, mdio, addr, regs, delay_ns=300):
        self.mdc, self.mdio, self.addr, self.regs = mdc, mdio, addr, regs
        self.delay = round(delay_ns / NS)
        self.pc = self.pd = 1
        self.ones, self.bits, self.out, self.edge, self.change = 0, None, [], -99, -99
        self.todo, self.errors, self.writes, self.reads = [], [], [], []

    def step(self, i, w):
        c, d = w[self.mdc], w[self.mdio]
        if d != self.pd:
            self.change = i
            if i == self.edge and not self.out:
                self.errors.append((i, 'changes with the clock edge'))
        if c and not self.pc:
            if self.edge > 0 and (i - self.edge) * NS < 400 - NS:
                self.errors.append((i, 'MDC too fast'))
            self.edge = i
            self.bit(i, d)
        self.pc, self.pd = c, d
        while self.todo and self.todo[0][0] <= i:
            self.level = self.todo.pop(0)[1]
        return {self.mdio: getattr(self, 'level', None)}

    def bit(self, i, d):
        if self.out:
            self.todo.append((i + self.delay, self.out.pop(0)))
            return
        if self.bits is None:
            if d:
                self.ones += 1
            elif self.ones >= 32:
                self.bits = [0]
            else:
                self.errors.append((i, f'preamble of {self.ones} ones'))
                self.ones = 0
            return
        self.bits.append(d)
        n = len(self.bits)
        v = int(''.join(map(str, self.bits)), 2)
        if n == 2 and v != 1:
            self.errors.append((i, 'bad start'))
        if n == 14 and v >> 10 == 6:                    # a read
            if v >> 5 & 31 == self.addr:
                r = self.regs[v & 31]
                self.reads.append(v & 31)
                # nothing in the first turnaround bit, 0 in the second, then the data
                self.out = [None, 0] + [r >> k & 1 for k in range(15, -1, -1)] + [None]
                self.todo.append((i + self.delay, self.out.pop(0)))
            self.bits, self.ones = None, 0
        if n == 32:
            if v >> 28 != 5 or v >> 16 & 3 != 2:
                self.errors.append((i, f'bad write frame {v:08x}'))
            if v >> 23 & 31 == self.addr:
                self.regs[v >> 18 & 31] = v & 0xffff
                self.writes.append((v >> 18 & 31, v & 0xffff))
            self.bits, self.ones = None, 0


class Station:
    """Bit-banged station; run() yields nothing until each frame is over."""

    def __init__(self, mdc, mdio, half):
        self.mdc, self.mdio, self.half, self.plan, self.got = mdc, mdio, half, [], []

    def frame(self, read, phy, reg, data=0):
        head = [1] * 32 + [0, 1] + ([1, 0] if read else [0, 1])
        head += [phy >> k & 1 for k in range(4, -1, -1)] + [reg >> k & 1 for k in range(4, -1, -1)]
        head += [None, None] + [None] * 16 if read else [1, 0] + [data >> k & 1 for k in range(15, -1, -1)]
        self.plan.append((read, head, []))

    def step(self, i, w):
        if not hasattr(self, 't0'):
            self.t0, self.k = i, 0
        if not self.plan:
            self.t0 = i
            return {self.mdc: 0, self.mdio: None}
        read, bits, seen = self.plan[0]
        k, ph = divmod(i - self.t0, 2 * self.half)
        if k >= len(bits) + 4:
            if read:
                self.got.append((seen[47], int(''.join(map(str, seen[48:64])), 2)))
            self.plan.pop(0)
            self.t0 = i + 1
            return {self.mdc: 0, self.mdio: None}
        if k >= len(bits):
            return {self.mdc: 0, self.mdio: None}
        if ph == self.half - 1:
            seen.append(w[self.mdio])
        return {self.mdc: int(ph >= self.half), self.mdio: bits[k]}
