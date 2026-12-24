import random
import pytest
from util import *
from obverse.wire.can import CanFrame, CanReceiver, CanTransmitter


def words(f):
    return [f.ident << 5 | f.rtr << 4, f.dlc << 12] + [b << 8 for b in f.data]


def heard(f, crc=0x4000):
    return [0x8000 | f.ident << 3 | f.rtr << 2, f.dlc, *f.data, crc]


def run(bus, n, refs=(), start=0):
    ext = {}
    for i in range(start, start + n):
        w = bus.step(ext)
        ext = {}
        for r in refs:
            if (r.step(i, {0: w & 1}) or {}).get(0) == 0:
                ext[0] = 0


def test_one_node_to_model_and_peers():
    a, b = chips(fw('can'), (I.B, I.B))
    ref = CanReceiver(0, 250_000)
    fs = [CanFrame(0x123, bytes([0, 0, 0xff, 0xff])), CanFrame(0x7ff, b''), CanFrame(0, bytes(8)),
          CanFrame(0x2aa, b'', rtr=True, dlc=3)]
    bus = Bus(a, b)
    run(bus, 3750, [ref])
    for f in fs:
        tx(a, *words(f))
    run(bus, 175000, [ref], 3750)
    print(ref.violations, ref.frames, rx(a), rx(b))
    assert ref.frames == fs and not ref.violations
    assert rx(a) == [0x5000] * 4 and rx(b) == sum(map(heard, fs), [])


@pytest.mark.parametrize('seed', range(6))
def test_loser_becomes_receiver_and_retries(seed):
    rng = random.Random(seed)
    for _ in range(1):
        ids = rng.sample(range(0x7f0), 3)
        n = rng.randrange(9)
        fs = [CanFrame(i, bytes(rng.randrange(256) for _ in range(n))) for i in ids]
        cs = chips(fw('can'), (I.B,) * 3)
        ref, bus = CanReceiver(0, 250_000, ack=False), Bus(*cs)
        run(bus, 3750, [ref])
        for c, f in zip(cs, fs):
            tx(c, *words(f))
        flips, ext = set(), {}
        for i in range(3750, 112500):
            before = [c.eng[0].role for c in cs]
            ref.step(i, {0: bus.step() & 1})
            flips |= {(k, len(ref.frames)) for k, c in enumerate(cs) if before[k] == I.A and
                      c.eng[0].role == I.B and c.eng[0].oe == 0 and c.eng[0].nxt is None and c.eng[0].m}
        # all three start together: the lowest identifier wins every round
        assert ref.frames == sorted(fs, key=lambda f: f.ident) and not ref.violations
        assert len(flips) >= 3                  # two losers in round one, one in round two
        for c, f in zip(cs, fs):
            assert [w for w in rx(c) if w != 0x5000] == [w for g in ref.frames if g != f for w in heard(g)]
            assert rx(c).count(0x5000) == 1


def test_receives_model_frames_with_clock_error():
    for err in (-0.004, 0.004):
        b, = chips(fw('can'), (I.B,))
        f = CanFrame(0x555, bytes(range(8)))
        t = CanTransmitter(0, f, 250_000, bit_rate_error=err, start=3750)
        run(Bus(b), 50000, [t])
        assert t.result == 'sent' and t.acked and rx(b) == heard(f)


def test_bad_crc_is_not_acknowledged():
    from obverse.wire.can import frame_bits, stuff
    f = CanFrame(0x321, b'\x12')
    bits = frame_bits(f)
    bits[22] ^= 1
    b, = chips(fw('can'), (I.B,))
    t = CanTransmitter(0, f, 250_000, start=3750, bits=[x for x, _ in stuff(bits)])
    run(Bus(b), 50000, [t])
    assert rx(b)[-1] == 0x4001 and not t.acked
