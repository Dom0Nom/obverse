"""SWD and JTAG."""
from util import *
from test_more import run
from obverse.tools import *
from obverse.wire.jtag import JtagChain, Tap, NEXT
from obverse.wire.swd import SwdTarget


def test_swd_probe_against_model():
    a, = chips(fw('swd'), (I.A,))
    t, bus = SwdTarget(0, 1), Bus(a)
    tx(a, *SWD_START, *swd_read(0, 0), *swd_write(0, 4, 0x50000000), *swd_read(0, 4), *swd_write(0, 8, 0xf0), *swd_read(1, 0xc), *swd_read(0, 0xc))
    run(bus, 70000, t)
    got = rx(a)
    ok = [got[k:k + 5] for k in range(0, len(got), 5)]
    print(t.violations, [[hex(x) for x in g] for g in ok], t.transactions)
    assert not t.violations and all(g[1] == 0x201 and g[4] == 0x300 for g in ok) and len(ok) == 6
    val = [g[2] | g[3] << 16 for g in ok]
    assert val[0] == 0x2BA01477 and val[1] == 0x50000000 and val[2] >> 28 == 15 and val[5] == 0x24770011


def test_swd_three_roles():
    a, b, m = chips(fw('swd'), (I.A, I.B, I.M))
    bus = Bus(a, b, m)
    r, w, late = swd_request(0, 1, 0), swd_request(1, 0, 4), swd_request(1, 1, 0xc)
    tx(b, 0x1477, 0x2ba0)
    tx(a, *swd_bits([1] * 24 + [0]), r, w, 0xbeef, 0xdead, late)
    run(bus, 22000)
    want = [0x100 | r, 0x201, 0x1477, 0x2ba0, 0x300, 0x100 | w, 0x201, 0xbeef, 0xdead, 0x300, 0x100 | late, 0x202]
    assert rx(a) == want and rx(b) == want and rx(m) == want and not bus.fights


def test_jtag_probe_against_chain():
    """Two devices in a chain: an IDCODE read, then BYPASS in both."""
    a, = chips(fw('jtag', HALF=40), (I.A,))
    t, bus = JtagChain(0, 1, 2, 3, [Tap(4, 0x4BA00477), Tap(5, 0x06433041)]), Bus(a)
    tx(a, *jtag_scan(0, 0, 64), *jtag_scan(1, 0x1ff, 9), *jtag_scan(0, 0x2d, 8), 5, *jtag_scan(0, 0, 32))
    run(bus, 40000, t)
    got = jtag_results(rx(a))
    print(got)
    assert [g[:2] for g in got] == [(0, 64), (1, 9), (0, 8), (0, 32)]
    assert got[0][3] == 0x4BA00477 << 32 | 0x06433041
    assert got[2][3] == 0x2d << 2 & 0xff            # two bypass bits of delay
    assert got[3][3] == 0x06433041                  # after the reset both are back at IDCODE


def test_jtag_three_roles():
    cs = a, b, m = chips(fw('jtag'), (I.A, I.B, I.M))
    for c in cs:
        c.mem[0x3fc:0x3fe] = 0x1041, 0x0643
        if c.log is not None:
            c.image = list(c.mem)
    bus = Bus(*cs)
    tx(a, *jtag_scan(0, 0x12345678, 32), *jtag_scan(1, 0xf, 4), *jtag_scan(0, 0x5a5, 12), 5, *jtag_scan(0, 0, 32))
    run(bus, 26000)
    want = [(0, 32, 0x12345678, 0x06431041), (1, 4, 0xf, 1), (0, 12, 0x5a5, 0xb4a), (0, 32, 0, 0x06431041)]
    print([[tuple(map(hex, g)) for g in jtag_results(rx(c))] for c in cs])
    assert jtag_results(rx(a)) == want and jtag_results(rx(m)) == want and \
        [g[:3] for g in jtag_results(rx(b))] == [g[:3] for g in want] and not bus.fights


def test_jtag_device_against_a_bit_banged_probe():
    b, = chips(fw('jtag'), (I.B,))
    b.mem[0x3fc:0x3fe] = 0x1041, 0x0643
    if b.log is not None:
        b.image = list(b.mem)
    bus, tms, tdo, state = Bus(b), [1] * 6 + [0, 1, 0, 0] + [0] * 5 + [1, 0, 0, 1, 0] + [0] * 26 + [1, 1, 0], [], 'TLR'
    for t in tms:                       # a pause in the middle of the scan, too
        for i in range(100):
            w = bus.step({0: 0, 1: t, 2: 0})
        if state == 'SHIFTDR':
            tdo.append(w >> 3 & 1)
        state = NEXT[state][t]
        for i in range(100):
            bus.step({0: 1, 1: t, 2: 0})
    assert state == 'RTI' and len(tdo) >= 32
    assert sum(v << i for i, v in enumerate(tdo[:32])) == 0x06431041
