import random
import pytest
from util import *
from obverse.wire.usb_ls import UsbLsReceiver, UsbLsTransmitter, crc5

PID = dict(OUT=0xe1, IN=0x69, SOF=0xa5, SETUP=0x2d, DATA0=0xc3, DATA1=0x4b, ACK=0xd2, NAK=0x5a)
GOOD, BAD, SILENT = 0x4000, 0x4001, 0x4002


def token(pid, addr, ep=0):
    v = addr | ep << 7
    return [PID[pid], v | crc5([v >> i & 1 for i in range(11)]) << 11]


def data(pid, b):
    return [PID[pid] | 0x200, *b[:-1], b[-1] | 0x100] if b else [PID[pid], 0]


def packets(words):
    """Splits what an engine pushed into (pid, bytes, verdict)."""
    out, cur = [], []
    for w in words:
        if w < 0x100:
            cur.append(w)
        else:
            out.append((cur[0] if cur else None, bytes(cur[1:]), w))
            cur = []
    return out


def start(roles, addr=5):
    cs = chips(fw('usb'), roles)
    for c in cs:
        c.mem[0x3ff] = addr
        if c.log is not None:
            c.image = list(c.mem)
    return cs


def run(bus, n, *refs):
    ext = {}
    for i in range(bus.cycle, bus.cycle + n):
        w = bus.step(ext)
        ext = {}
        for r in refs:
            ext.update(r.step(i, {0: w & 1, 1: w >> 1 & 1}) or {})


def test_whole_conversation():
    """SETUP, IN with NAK, IN with data, OUT: every ACK and NAK comes by itself."""
    a, b, m = start((I.A, I.B, I.M))
    bus, ref = Bus(a, b, m, down=2), UsbLsReceiver(1, 0)
    req, back, ones = bytes([0x80, 6, 0, 1, 0, 0, 0x12, 0]), bytes([0x12, 1, 0x10, 1, 0xff, 0xff, 0xff, 8]), b'\xff\xff\xff'
    tx(a, *token('SETUP', 5), *data('DATA0', req), *token('IN', 5))
    run(bus, 13000, ref)
    tx(b, *data('DATA1', back))
    tx(a, *token('IN', 5), *token('OUT', 5), *data('DATA1', b''), *token('OUT', 5, 1), *data('DATA0', ones))
    run(bus, 26000, ref)
    want = [('SETUP', None), ('DATA0', req), ('ACK', None), ('IN', None), ('NAK', None), ('IN', None), ('DATA1', back),
            ('ACK', None), ('OUT', None), ('DATA1', b''), ('ACK', None), ('OUT', None), ('DATA0', ones), ('ACK', None)]
    got = [(p.pid, p.data if p.pid.startswith('DATA') else None) for p in ref.packets]
    print(ref.errors, got)
    assert got == want and all(p.crc_ok for p in ref.packets) and not ref.errors and not bus.fights
    for c, sender in ((a, 'device'), (b, 'host'), (m, None)):
        assert all(v == GOOD for _, _, v in packets(rx(c)))
    assert [PID[p] for p, _ in want] == [p for p, _, _ in packets(rx(m))]
    assert [d[:-2] for p, d, _ in packets(rx(b)) if p in (PID['DATA0'], PID['DATA1'])] == [req, b'', ones]
    assert [d[:-2] for p, d, _ in packets(rx(a)) if p == PID['DATA1']] == [back]


@pytest.mark.parametrize('err', (-.015, 0, .015))
def test_device_against_model(err):
    b, = start((I.B,))
    host, seen, bus = UsbLsTransmitter(1, 0, bit_rate_error=err), UsbLsReceiver(1, 0), Bus(b, down=2)
    run(bus, 500, host)
    for step in range(3):
        [lambda: (host.send_token('SETUP', 5, 0),), lambda: host.send_data('DATA0', bytes(range(8))),
         lambda: host.send_token('IN', 5, 0)][step]()
        run(bus, 7000, host, seen)
    names = [p.pid for p in seen.packets]
    print(names, seen.errors, packets(rx(b)))
    assert names == ['SETUP', 'DATA0', 'ACK', 'IN', 'NAK'] and not seen.errors and not bus.fights
    assert packets(rx(b))[1][1][:-2] == bytes(range(8))


def test_other_address_and_silence():
    """A device keeps quiet for other addresses, and the host reports the silence."""
    a, b, m = start((I.A, I.B, I.M))
    bus = Bus(a, b, m, down=2)
    tx(a, *token('IN', 6), *token('IN', 5))
    run(bus, 9000)
    assert [(p, v) for p, _, v in packets(rx(a))] == [(None, SILENT), (PID['NAK'], GOOD)]
    assert [(p, v) for p, _, v in packets(rx(m))] == [(PID['IN'], GOOD), (None, SILENT), (PID['IN'], GOOD), (PID['NAK'], GOOD)]


def test_damaged_packet_is_not_acknowledged():
    b, = start((I.B,))
    host, seen, bus = UsbLsTransmitter(1, 0), UsbLsReceiver(1, 0), Bus(b, down=2)
    run(bus, 500, host)
    host.send_token('SETUP', 5, 0)
    run(bus, 4000, host, seen)
    host._enqueue_packet(host._pid_bits('DATA0') + [1, 0, 0, 1] * 8)
    run(bus, 5000, host, seen)
    assert [p.pid for p in seen.packets] == ['SETUP', 'DATA0'] and packets(rx(b))[-1][2] == BAD
