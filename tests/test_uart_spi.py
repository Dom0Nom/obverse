import pytest
from util import *
from obverse.wire.uart import UartRx, UartTx
from obverse.wire.spi import SpiSlave, SpiMaster


def test_uart_three_roles():
    a, b, m = chips(fw('uart'), (I.A, I.B, I.M))
    bus, ref, data = Bus(a, b, m), UartRx(0, 115107.9), [0x55, 0, 0xff, 0xa3, 0x5a]
    tx(a, *data)
    for i in range(30000):
        ref.step(i, {0: bus.step() & 1})
    assert ref.bytes == data and not ref.errors
    assert rx(b) == data and rx(m) == data and not bus.fights


@pytest.mark.parametrize('err', (-.02, 0, .02))
def test_uart_listener_against_model(err):
    b, = chips(fw('uart'), (I.B,))
    if True:
        bus, t = Bus(b), UartTx(0, 115107.9, baud_error=err)
        t.send([0x31, 0x80, 0x7f])
        for _ in range(1000):
            bus.step()
        for i in range(16000):
            v = t.step(i, {0: 1})
            bus.step({0: v[0] if isinstance(v, dict) else v})
        assert rx(b)[-3:] == [0x31, 0x80, 0x7f], (err, rx(b))


def test_spi_three_roles():
    a, b, m = chips(fw('spi'), (I.A, I.B, I.M))
    out, back = [0x9f, 0x00, 0x1ff], [0x11, 0xee, 0x42]
    tx(a, *out); tx(b, *back, 0, 0)
    bus = Bus(a, b, m)
    for _ in range(4000):
        bus.step()
    sent = [x & 0xff for x in out]
    assert rx(a) == back and rx(b) == sent
    assert rx(m) == [x for p in zip(sent, back) for x in p] and not bus.fights


def test_spi_controller_against_model():
    a, = chips(fw('spi'), (I.A,))
    s = SpiSlave(0, 1, 2, 3, response=lambda i, m: (0xC3, 0x18, 0x7e)[i] if i < 3 else 0)
    tx(a, 0x9f, 0x35, 0x1f0)
    bus, ext = Bus(a), {}
    for i in range(5000):
        w = bus.step(ext)
        ext = s.step(i, {k: w >> k & 1 for k in range(4)})
    print(s.transactions, s.violations)
    assert rx(a) == [0xC3, 0x18, 0x7e] and not s.violations and not bus.fights
    assert bytes(s.transactions[0][0]) == bytes([0x9f, 0x35, 0xf0])


def test_spi_target_against_model():
    b, = chips(fw('spi'), (I.B,))
    m = SpiMaster(0, 1, 2, 3, half=24, gap=60)
    tx(b, 0xA5, 0x3C, 0x99, 0, 0)
    bus, ext = Bus(b), {0: 0, 3: 1}
    for i in range(9000):
        w = bus.step(ext)
        if i == 500:
            m.transfer([0x12, 0x34, 0xfe])
        ext = {**{0: 0, 3: 1}, **m.step(i, {k: w >> k & 1 for k in range(4)})}
    print(vars(m))
    assert m.received == [bytes([0xA5, 0x3C, 0x99])]
    assert rx(b) == [0x12, 0x34, 0xfe] and not bus.fights
