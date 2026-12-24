"""Protocols that were programmed after the hardware was finished, without
changing it: MDIO, I2S and DMX512."""
import random
import pytest
from util import *
from test_more import run
from obverse.wire import dmx, i2s, mdio


def rd(phy, reg): return 0x6000 | phy << 7 | reg << 2 | 2
def wr(phy, reg): return 0x5000 | phy << 7 | reg << 2 | 2
def head(word, absent=0): return word >> 2 & 0x1fff | absent << 15


def test_mdio_station():
    a, = chips(fw('mdio', HALF=12), (I.A,))
    phy = mdio.Phy(0, 1, 7, {k: 0x1111 * k & 0xffff for k in range(32)})
    tx(a, rd(7, 2), wr(7, 4), 0xbeef, rd(7, 4), rd(3, 2), rd(7, 31))
    run(Bus(a), 13000, phy)
    print([hex(x) for x in rx(a)], phy.errors)
    assert rx(a) == [head(rd(7, 2)), 0x2222, head(wr(7, 4)), 0xbeef, head(rd(7, 4)), 0xbeef,
                     head(rd(3, 2), 1), 0xffff, head(rd(7, 31)), 0x1111 * 31 & 0xffff]
    assert phy.writes == [(4, 0xbeef)] and not phy.errors


def test_mdio_phy():
    prog = fw('mdio', PHY=5)
    b, m = chips(prog, (I.B, I.M))
    for c in (b, m):
        c.mem[0x3e0:0x400] = [0xa000 + k for k in range(32)]
        if os.environ.get('RTL'):
            c.image = list(c.mem)
    s = mdio.Station(0, 1, 40)
    s.frame(1, 5, 3); s.frame(0, 5, 9, 0x1234); s.frame(1, 5, 9); s.frame(1, 6, 9); s.frame(0, 6, 9, 0x7777); s.frame(1, 5, 9)
    run(Bus(b, m), 34000, s)
    assert s.got == [(0, 0xa003), (0, 0x1234), (1, 0xffff), (0, 0x1234)]
    assert rx(m) == [head(rd(5, 3)), 0xa003, head(wr(5, 9)), 0x1234, head(rd(5, 9)), 0x1234,
                     head(rd(6, 9), 1), 0xffff, head(wr(6, 9)), 0x7777, head(rd(5, 9)), 0x1234]


def test_mdio_three_roles():
    a, b, m = chips(fw('mdio'), (I.A, I.B, I.M))
    bus = Bus(a, b, m)
    tx(a, wr(1, 0), 0x9140, rd(1, 0), rd(2, 0))
    run(bus, 16500)
    want = [head(wr(1, 0)), 0x9140, head(rd(1, 0)), 0x9140, head(rd(2, 0), 1), 0xffff]
    assert rx(a) == want == rx(m) and not bus.fights


def test_i2s():
    a, b, m = chips(fw('i2s'), (I.A, I.B, I.M))
    r, ref = random.Random(1), i2s.Receiver(0, 1, 2)
    words = [r.randrange(65536) for _ in range(12)]
    tx(a, *words)
    bus = Bus(a, b, m)
    run(bus, 9500, ref)
    assert rx(b)[:11] == words[:11] == rx(m)[:11] and not bus.fights
    assert ref.words[:10] == [(k & 1, 16, w) for k, w in enumerate(words)][:10]
    steps = {y - x for x, y in zip(ref.rises[20:300], ref.rises[21:301])}
    assert steps == {40}                                # a steady clock: 1.5 MHz, 46.875 kHz stereo


def test_i2s_joining_late():
    a, = chips(fw('i2s'), (I.A,))
    words = [0x8001 + 0x111 * k for k in range(12)]
    tx(a, *words)
    bus = Bus(a)
    run(bus, 1111)
    b, = chips(fw('i2s'), (I.B,))
    bus.chips += (b,)
    run(bus, 8500)
    assert len(rx(b)) >= 6 and rx(b) == words[2:2 + len(rx(b))] or rx(b) == words[4:4 + len(rx(b))]


def test_dmx():
    a, b, m = chips(fw('dmx'), (I.A, I.B, I.M))
    ref, bus = dmx.Fixture(0), Bus(a, b, m)
    tx(a, 0x100, 0, 0xff, 0x55, 0, 0x100, 0, 1, 0x80)
    run(bus, 36000, ref)
    print(ref.packets, ref.errors)
    assert ref.packets == [[0, 255, 0x55, 0], [0, 1, 0x80]] and not ref.errors
    assert rx(b) == rx(m) == [0x100, 0, 0xff, 0x55, 0, 0x100, 0, 1, 0x80]


@pytest.mark.parametrize('brk,mark', [(88, 8), (176, 40), (900, 300)])
def test_dmx_fixture(brk, mark):
    b, = chips(fw('dmx'), (I.B,))
    con, bus = dmx.Console(0, brk, mark), Bus(b)
    run(bus, 500, con)
    con.packet([0, 0, 200]); con.packet([0, 7])
    run(bus, 2 * (brk + mark) * 60 + 5 * 2700 + 500, con)
    assert rx(b) == [0x100, 0, 0, 200, 0x100, 0, 7]


def test_stop_releases_the_wires():
    a, b = chips(fw('uart', BIT=60), (I.A, I.B))
    bus = Bus(a, b)
    tx(a, 0x00)
    run(bus, 400)
    assert a.pad_oe & 1 and not a.pad_v & 1            # in the middle of a zero
    a.stop(0)
    run(bus, 3)
    assert not a.pad_oe


@pytest.mark.parametrize('bit,delay', [(4, 0), (4, 2), (5, 0), (5, 3)])
def test_fast_spi_reads_a_flash(bit, delay):
    from obverse.wire.spi import SpiFlashLike

    class Late(SpiFlashLike):               # clock to output of the device, in cycles
        pipe = [None] * delay

        def step(self, i, w):
            self.pipe = self.pipe + [super().step(i, w)[2]]
            v, self.pipe = self.pipe[0], self.pipe[1:]
            return {2: v}
    a, = chips(fw('spifast', BIT=bit), (I.A,))
    mem = bytearray((k * 73 + 5) & 255 for k in range(256))
    f, bus = Late(0, 1, 2, 3, mem=mem, jedec_id=(0xef, 0x40, 0x18)), Bus(a)
    run(bus, 100, f)
    tx(a, 2, 4, 0x0300, 0x0010, 1, 1, 0x9fef)
    run(bus, 4000, f)
    print([hex(x) for x in rx(a)], f.transactions, f.violations)
    assert rx(a)[:4] == [mem[k] << 8 | mem[k + 1] for k in range(16, 24, 2)] and not f.violations
    sck = [w & 1 for w in bus.trace]
    up = [i for i in range(1, len(sck)) if sck[i] > sck[i - 1]]
    assert min(y - x for x, y in zip(up, up[1:])) == bit
    assert min(sum(sck[i:i + bit]) for i in up) == bit - bit // 2


def test_fast_spi_writes_a_display():
    from obverse.wire.spi import SpiSlave
    a, = chips(fw('spifast', BIT=2), (I.A,))
    s, bus = SpiSlave(0, 1, 2, 3), Bus(a)
    words = [0x1234, 0x8001, 0xffff, 0x0000, 0xa5c3]
    run(bus, 100, s)
    tx(a, 5, 0, *words)
    run(bus, 1200, s)
    assert s.transactions[-1][0] == b''.join(w.to_bytes(2, 'big') for w in words) and not s.violations
