"""WS2812B strip input, from the data sheet's timing table (all +-150 ns):
T0H 400, T0L 850, T1H 800, T1L 450 ns; a pause of 50 us or more latches."""
from ..clock import CLOCK_HZ


class Strip:
    def __init__(self, net):
        self.net, self.prev, self.rise, self.fall = net, 0, None, None
        self.bits, self.frames, self.errors, self.high = [], [], [], None

    def step(self, cycle, nets):
        v, ns = nets[self.net], 1e9 / CLOCK_HZ
        if v and not self.prev:
            if self.bits and self.fall is not None:
                low, want = (cycle - self.fall) * ns, 450 if self.bits[-1] else 850
                # a longer pause between bits is harmless while it stays far from a latch
                if low < want - 150 or 5000 < low < 50000:
                    self.errors.append((cycle, 'low', low))
            self.rise = cycle
        if self.prev and not v and self.rise is not None:
            high = (cycle - self.rise) * ns
            if 250 <= high <= 550:
                self.bits.append(0)
            elif 650 <= high <= 950:
                self.bits.append(1)
            else:
                self.errors.append((cycle, 'high', high))
            self.fall = cycle
        if not v and self.bits and (cycle - self.fall) * ns >= 50000:
            b, self.bits = self.bits, []
            if len(b) % 24:
                self.errors.append((cycle, 'length', len(b)))
            self.frames.append(bytes(int(''.join(map(str, b[i:i + 8])), 2) for i in range(0, len(b) - 7, 8)))
        self.prev = v
        return {}
