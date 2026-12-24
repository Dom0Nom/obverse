"""DMX512 receiver and sender, from ANSI E1.11: 250 kbit/s, one start bit,
eight data bits, two stop bits; a receiver accepts a break of 88 us and a mark
of 8 us, a sender makes at least 92 and 12."""
from ..clock import CLOCK_HZ

US = CLOCK_HZ // 1000000


class Fixture:
    def __init__(self, net):
        self.net, self.prev, self.since, self.packets, self.errors, self.at = net, 1, 0, [], [], None

    def step(self, i, w):
        v = w[self.net]
        if v != self.prev:
            length = (i - self.since) / US
            if v and self.at is None and length >= 88:
                if length < 92:
                    self.errors.append((i, 'short break', length))
                self.packets.append([])
                self.mark = i
            if not v and self.packets and not self.packets[-1] and self.at is None and (i - self.mark) / US < 12:
                self.errors.append((i, 'short mark'))
            if not v and self.at is None:
                self.at, self.bits = i, []
            self.since, self.prev = i, v
        if self.at is not None and (i - self.at - 2 * US) % (4 * US) == 0:
            self.bits.append(v)
            if len(self.bits) == 11:
                b, self.at = self.bits, None
                if not any(b):
                    pass                                        # the beginning of a break
                elif b[0] or not (b[9] and b[10]):
                    self.errors.append((i, 'framing', b))
                elif self.packets:
                    self.packets[-1].append(sum(x << k for k, x in enumerate(b[1:9])))


class Console:
    def __init__(self, net, brk=92, mark=12):
        self.net, self.wave, self.brk, self.mark = net, [], brk, mark

    def packet(self, levels):
        self.wave += [(0, self.brk), (1, self.mark)]
        for b in levels:
            self.wave += [(0, 4)] + [(b >> k & 1, 4) for k in range(8)] + [(1, 8)]

    def step(self, i, w):
        if not self.wave:
            return {self.net: 1}
        if not hasattr(self, 'end') or self.end is None:
            self.end = i + self.wave[0][1] * US
        v = self.wave[0][0]
        if i + 1 >= self.end:
            self.wave.pop(0)
            self.end = i + 1 + self.wave[0][1] * US if self.wave else None
        return {self.net: v}
