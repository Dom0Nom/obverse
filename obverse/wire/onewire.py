"""1-Wire devices from the DS18B20 data sheet: a thermometer and a bus master.
Both only pull low or let go; the wire has a pull-up."""
from ..clock import CLOCK_HZ

US = CLOCK_HZ // 1_000_000


def crc8(data):
    """x^8 + x^5 + x^4 + 1, reflected, bytewise table-free form."""
    c = 0
    for b in data:
        c ^= b
        for _ in range(8):
            c = c >> 1 ^ 0x8c if c & 1 else c >> 1
    return c


class Thermometer:
    """ROM commands 33 and CC; functions 44, BE and 4E."""

    def __init__(self, net, rom, scratch):
        self.net, self.rom, self.scratch = net, bytes(rom), bytearray(scratch)
        self.prev, self.fall, self.low_until, self.present = 1, 0, -1, None
        self.bits, self.want, self.out, self.state, self.log, self.errors = [], None, [], 'idle', [], []

    def step(self, cycle, nets):
        v = nets[self.net]
        if self.prev and not v:
            self.fall = cycle
            if self.present is None and cycle <= self.low_until:
                pass                                    # its own presence pulse
            elif self.state == 'read' and self.out:
                if not self.out.pop(0):
                    self.low_until = cycle + 30 * US    # a zero is held for at least 15 us
            elif self.state in ('rom', 'function', 'write'):
                self.want = cycle + 30 * US             # the window is 15 to 60 us
        if self.want is not None and cycle >= self.want:
            self.want = None
            self.bits.append(v)
            if len(self.bits) == 8:
                self.byte(sum(b << i for i, b in enumerate(self.bits)))
                self.bits = []
        if not self.prev and v:
            low = (cycle - self.fall) / US
            if low >= 480:
                self.state, self.bits, self.want, self.out = 'rom', [], None, []
                self.present = cycle + 30 * US
                self.log.append('reset')
            elif low < 1 or low > 125:
                self.errors.append((cycle, 'low pulse', low))
        if self.present is not None and cycle >= self.present:
            self.low_until, self.present = cycle + 120 * US, None
        self.prev = v
        return {self.net: 0 if cycle < self.low_until else None}

    def send(self, data):
        self.state, self.out = 'read', [b >> i & 1 for b in data for i in range(8)]

    def byte(self, b):
        self.log.append(b)
        if self.state == 'rom':
            if b == 0x33:
                self.send(self.rom)
            else:
                self.state = 'function' if b == 0xcc else 'idle'
        elif self.state == 'function':
            if b == 0xbe:
                self.send(self.scratch[:8] + bytes([crc8(self.scratch[:8])]))
            self.count = 0
            self.state = {0xbe: 'read', 0x4e: 'write'}.get(b, 'idle')
        elif self.state == 'write':
            self.scratch[2 + self.count] = b
            self.count += 1
            if self.count == 3:
                self.state = 'idle'


class Master:
    def __init__(self, net):
        self.net, self.level, self.now, self.gen, self.got, self.presence = net, None, 1, None, [], []

    def talk(self, send, read=0):
        self.gen = self.run(send, read)

    def wait(self, us):
        for _ in range(int(us * US)):
            yield

    def run(self, send, read):
        self.level = 0
        yield from self.wait(500)
        self.level = None
        yield from self.wait(70)
        self.presence.append(not self.now)
        yield from self.wait(430)
        for bit in [b >> i & 1 for b in send for i in range(8)]:
            self.level = 0
            yield from self.wait(5 if bit else 65)
            self.level = None
            yield from self.wait(65 if bit else 5)
        out = []
        for _ in range(8 * read):
            self.level = 0
            yield from self.wait(3)
            self.level = None
            yield from self.wait(10)                    # must be read within 15 us
            out.append(self.now)
            yield from self.wait(57)
        self.got.append(bytes(sum(b << i for i, b in enumerate(out[k:k + 8])) for k in range(0, len(out), 8)))

    def step(self, cycle, nets):
        self.now = nets[self.net]
        if self.gen is not None and next(self.gen, 0) == 0:
            self.gen = None
        return {self.net: self.level}
