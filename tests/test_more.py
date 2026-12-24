"""The smaller programs, each against models written from the specifications."""
import random
import pytest
from util import *
from obverse.wire.eth10 import Receiver, packet
from obverse.wire.onewire import Master, Thermometer, crc8
from obverse.wire.ps2 import Ps2Device, Ps2Host
from obverse.wire.spi import SpiSlave
from obverse.wire.ws2812 import Strip


def run(bus, n, *refs):
    ext = {}
    for i in range(bus.cycle, bus.cycle + n):
        w = bus.step(ext)
        ext = {}
        for r in refs:
            for k, v in (r.step(i, {k: w >> k & 1 for k in range(10)}) or {}).items():
                if v is not None:
                    ext[k] = v


@pytest.mark.parametrize('mode', range(4))
def test_spi_modes(mode):
    """Three roles, then the controller alone against the model."""
    prog = fw('spi13' if mode & 1 else 'spi', IDLE=mode >> 1)
    a, b, m = chips(prog, (I.A, I.B, I.M))
    out, back = [0x9f, 0x00, 0x1ff], [0x11, 0xee, 0x42]
    tx(a, *out); tx(b, *back, 0, 0)
    bus = Bus(a, b, m)
    run(bus, 4500)
    sent = [x & 0xff for x in out]
    assert rx(a) == back and rx(b) == sent and rx(m) == [x for p in zip(sent, back) for x in p] and not bus.fights
    a, = chips(prog, (I.A,))
    s = SpiSlave(0, 1, 2, 3, mode=mode, response=lambda i, m: (0xC3, 0x18, 0x7e)[i] if i < 3 else 0, min_setup_cycles=5, min_hold_cycles=5)
    run(Bus(a), 300)
    tx(a, 0x9f, 0x35, 0x1f0)
    run(Bus(a), 4500, s)
    print(s.transactions, s.violations)
    assert rx(a) == [0xC3, 0x18, 0x7e] and not s.violations and bytes(s.transactions[-1][0]) == b'\x9f\x35\xf0'


def test_ps2_keyboard():
    a, b = chips(fw('ps2'), (I.A, I.B))
    ref, bus = Ps2Host(0, 1), Bus(a, b)
    tx(a, 0x1c, 0xf0, 0xff)
    run(bus, 200000, ref)
    print(ref.violations)
    assert ref.bytes == [0x1c, 0xf0, 0xff] == rx(b) and not ref.violations


def test_ps2_computer():
    b, = chips(fw('ps2'), (I.B,))
    dev, bus = Ps2Device(0, 1, period_us=70, setup_us=10), Bus(b)
    run(bus, 6000)
    dev.send([0x1c, 0x5a]); dev.send([0x5a], bad_parity=True); dev.send([0x33], bad_stop=True); dev.send([0x81])
    run(bus, 300000, dev)
    assert rx(b) == [0x1c, 0x5a, 0x15a, 0x233, 0x81]


def test_ws2812():
    a, b = chips(fw('ws2812'), (I.A, I.B))
    s, bus = Strip(0), Bus(a, b, down=1)
    one, two = [0x10, 0xff, 0x00, 0xa5, 0x5a, 0x33], [1, 2, 0x80]
    tx(a, *one[:-1], one[-1] | 0x100, *two[:-1], two[-1] | 0x100)
    run(bus, 48000, s)
    print(s.errors)
    assert s.frames == [bytes(one), bytes(two)] and rx(b) == one + two and not s.errors


ROM = bytes([0x28, 1, 2, 3, 4, 5, 6])
SCRATCH = bytes([0x91, 1, 0x4b, 0x46, 0x7f, 0xff, 0x0c, 0x10])


def test_onewire_three_roles():
    a, b, m = cs = chips(fw('onewire', US=12), (I.A, I.B, I.M))      # a fifth of real time
    rom, scratch = ROM + bytes([crc8(ROM)]), SCRATCH + bytes([crc8(SCRATCH)])
    for c in cs:
        c.mem[0x3e0:0x3f1] = rom + scratch
        if c.log is not None:
            c.image = list(c.mem)
    tx(a, 0x33, 0xcc, 0xbe, 0xcc, 0x4e, 1, 2, 3, 0xcc, 0x44)
    run(Bus(*cs), 260000)
    want = [0x33, *rom, 0x100, 0xcc, 0xbe, *scratch, 0x100, 0xcc, 0x4e, 1, 2, 3, 0xcc, 0x44]
    assert rx(a) == want and rx(b) == want and rx(m) == want


def test_onewire_master_against_model():
    a, = chips(fw('onewire'), (I.A,))
    t, bus = Thermometer(0, ROM + bytes([crc8(ROM)]), SCRATCH), Bus(a)
    tx(a, 0xcc, 0x4e, 7, 8, 9)
    run(bus, 260000, t)
    tx(a, 0x33)
    run(bus, 350000, t)
    print(t.log, t.errors)
    assert t.log == ['reset', 0xcc, 0x4e, 7, 8, 9, 'reset', 0x33] and not t.errors
    assert t.scratch[2:5] == bytes([7, 8, 9]) and rx(a) == [0xcc, 0x4e, 7, 8, 9, 0x33, *ROM, crc8(ROM), 0x100]


def test_onewire_nobody():
    a, = chips(fw('onewire'), (I.A,))
    tx(a, 0x33)
    run(Bus(a), 70000)
    assert rx(a) == [0x200]


def test_onewire_thermometer_against_model():
    b, = chips(fw('onewire'), (I.B,))
    rom = ROM + bytes([crc8(ROM)])
    b.mem[0x3e0:0x3e8] = rom
    if b.log is not None:
        b.image = list(b.mem)
    h, bus = Master(0), Bus(b)
    run(bus, 5000, h)
    h.talk([0x33], 8)
    run(bus, 370000, h)
    assert h.presence == [True] and h.got == [rom]


def test_ethernet_10base_t():
    """Engines 0 and 2 send TD+ and TD-; levels, bit cells and FCS are checked."""
    r = random.Random(1)
    c, = chips(fw('eth10tx'), (I.A,), 0x3298)
    c.go(2, 0, I.B, 0x3298)
    bits = packet(b'\xff' * 6 + b'\x02\0\0\0\0\1\x08\x06' + bytes(r.randrange(256) for _ in range(46)))
    words = [sum(b << i for i, b in enumerate(bits[k:k + 16])) for k in range(0, len(bits), 16)]
    assert len(words) % 2 == 0
    c.mem[0x200:0x200 + len(words)] = words
    if c.log is not None:
        c.image = list(c.mem)
    ref, bus = Receiver(8, 9), Bus(c, down=0x300)
    run(bus, 1000, ref)
    for _ in range(2):
        c.feed[2].append(len(words) // 2)
        run(bus, 8, ref)
        c.feed[0].append(len(words) // 2)
        run(bus, 5500, ref)
    frames, pulses, errors = ref.decode()
    want = bytes(sum(b << i for i, b in enumerate(bits[k:k + 8])) for k in range(64, len(bits) - 32, 8))
    print(pulses, errors[:5], [len(f) for f in frames])
    assert frames == [want] * 2 and not errors and pulses == [(12, 1)] * 2 and not bus.fights
