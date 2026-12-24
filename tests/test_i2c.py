import pytest
from util import *
from obverse.wire.i2c import I2cTarget, I2cBusMonitor


def run(bus, n, refs=()):
    ext = {}
    for i in range(n):
        w = bus.step(ext)
        ext = {}
        for r in refs:
            for k, v in (r.step(i, {0: w & 1, 1: w >> 1 & 1}) or {}).items():
                if v == 0:
                    ext[k] = 0


SLOW = dict(LOW=210, HIGH=300, HOLD=90, BUF=300)


@pytest.mark.parametrize('mode,kw', [('fast', {}), ('standard', SLOW)])
def test_write_three_roles(mode, kw):
    a, b, m = chips(fw('i2c', **kw), (I.A, I.B, I.M))
    mon = I2cBusMonitor(0, 1, mode)
    tx(a, 0x1a0, 0x12, 0x34, 0x400)
    run(Bus(a, b, m), 25000, [mon])
    want = [0x1a0, 0x12, 0x34, 0x400]
    print(mon.events, mon.violations)
    assert rx(a) == want and rx(b) == want and rx(m) == want
    assert not mon.violations


def test_read_and_nack():
    a, b, m = chips(fw('i2c'), (I.A, I.B, I.M))
    mon = I2cBusMonitor(0, 1, 'fast')
    tx(a, 0x1a1, 0x200, 0x300, 0x400, 0x1c0, 0x400)
    tx(b, 0xde, 0xad)
    run(Bus(a, b, m), 17500, [mon])
    want = [0x1a1, 0xde, 0xad, 0x400, 0x9c0, 0x400]
    print(mon.events, mon.violations)
    assert rx(a) == want and rx(b) == want and rx(m) == want and not mon.violations


def test_slow_target_stretches():
    a, b = chips(fw('i2c'), (I.A, I.B))
    tx(a, 0x1a1, 0x200, 0x300, 0x400)
    bus = Bus(a, b)
    run(bus, 11250)
    assert len(rx(a)) == 1 and bus.trace[-1] & 1 == 0     # clock held low, no data yet
    tx(b, 0x77, 0x88)
    run(bus, 11250)
    assert rx(a) == [0x1a1, 0x77, 0x88, 0x400]


@pytest.mark.parametrize('mode,kw', [('fast', {}), ('standard', SLOW)])
def test_controller_against_model(mode, kw):
    a, = chips(fw('i2c', **kw), (I.A,))
    t = I2cTarget(0, 1, 0x50, regs=bytes(range(16, 32)), mode=mode)
    tx(a, 0x1a0, 0x03, 0x1a1, 0x200, 0x300, 0x400)
    run(Bus(a), 45000, [t])
    print(t.events, t.violations)
    assert rx(a) == [0x1a0, 0x03, 0x1a1, 19, 20, 0x400] and not t.violations
