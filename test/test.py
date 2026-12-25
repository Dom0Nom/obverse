"""Pin-level tests: everything goes through the host port and the pads, so the
same file runs on the RTL and on the routed netlist."""
import os
import pathlib
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles
from obverse import isa as I
from obverse.asm import assemble
from obverse.host import Host
from obverse.tools import jtag_results, jtag_scan, swd_bits, swd_request

FW = pathlib.Path(__file__).resolve().parent.parent / 'fw'


def fw(name, **kw):
    return assemble((FW / f'{name}.obv').read_text(), **kw)


async def boot(dut):
    cocotb.start_soon(Clock(dut.clk, int(os.environ.get('PERIOD_PS', 16666)), unit='ps').start())
    dut.ena.value, dut.ui_in.value, dut.ext_v.value, dut.ext_oe.value, dut.rst_n.value = 1, 0x80, 0, 0, 0
    await ClockCycles(dut.clk, 10)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 6)

    async def xfer(data, half=6):
        out = []
        dut.ui_in.value = 0x00
        await ClockCycles(dut.clk, half)
        for byte in data:
            v = 0
            for k in range(8):
                bit = byte >> 7 - k & 1
                dut.ui_in.value = bit << 6
                await ClockCycles(dut.clk, half)
                b = dut.uo_out.value[3]
                v = v << 1 | (int(b) if b.is_resolvable else 0)
                dut.ui_in.value = bit << 6 | 0x20
                await ClockCycles(dut.clk, half)
            out.append(v)
        dut.ui_in.value = 0x00
        await ClockCycles(dut.clk, half)
        dut.ui_in.value = 0x80
        await ClockCycles(dut.clk, half)
        return bytes(out)
    return Host(xfer)


async def collect(host, engines, n, tries=60):
    got = {e: [] for e in engines}
    for _ in range(tries):
        for e in engines:
            got[e] += await host.take(e)
        if all(len(g) >= n for g in got.values()):
            break
    return got


@cocotb.test()
async def test_memory_and_status(dut):
    h = await boot(dut)
    words = [0xdeadbeef, 0x00000000, 0xffffffff, 0x12345678]
    await h.load(words, 0x3fc)
    assert await h.read(4, 0x3fc) == words
    s = await h.status()
    assert not any(e['on'] for e in s['engines']) and not s['overrun'] and not s['fight']


@cocotb.test()
async def test_chip_talks_to_itself(dut):
    """Three engines, one program, one pair of wires: controller, target, sniffer."""
    h = await boot(dut)
    await h.load(fw('i2c').words)
    for e, role in ((1, I.B), (2, I.M), (0, I.A)):
        await h.start(e, role)
    await h.send(1, [0x5a, 0xc3])
    await h.send(0, [0x1a1, 0x200, 0x300, 0x400])
    got = await collect(h, (0, 1, 2), 4)
    dut._log.info(str(got))
    assert got == {e: [0x1a1, 0x5a, 0xc3, 0x400] for e in (0, 1, 2)}
    s = await h.status()
    assert not s['fight'] and not s['overrun']


@cocotb.test()
async def test_two_protocols_at_once(dut):
    """UART on pin 4 beside SPI on pins 0-3, both ends of each on this chip."""
    h = await boot(dut)
    spi, uart = fw('spi'), fw('uart', BIT=60)
    await h.load(spi.words)
    n = len(spi.words)
    await h.load(uart.at(n), n)
    await h.start(1, I.B)
    await h.send(1, [0x81, 0x7e, 0, 0])
    await h.start(3, I.B, 0x7654, n)
    await h.start(0, I.A)
    await h.start(2, I.A, 0x7654, n)
    await h.send(2, [0x55, 0x99, 0x0f])
    await h.send(0, [0x3c, 0x1a5])
    got = await collect(h, (0, 1), 2)
    ser = await collect(h, (3,), 3)
    dut._log.info(f'{got} {ser}')
    assert got[0][:2] == [0x81, 0x7e] and got[1][:2] == [0x3c, 0xa5]
    assert ser[3] == [0x55, 0x99, 0x0f]


@cocotb.test()
async def test_no_word_is_lost_between_reads(dut):
    """The queue is read while words keep arriving: each comes out exactly once."""
    h = await boot(dut)
    await h.load(fw('uart', BIT=60).words)
    await h.start(1, I.B, 0x7654)
    await h.start(0, I.A, 0x7654)
    want, got = [(37 * i + 11) & 0xff for i in range(48)], []
    for i in range(0, 48, 12):
        await h.send(0, want[i:i + 12])
        got += await h.take(1)
    for _ in range(80):
        got += await h.take(1)
        if len(got) >= 48:
            break
    assert got == want
    s = await h.status()
    assert not s['engines'][1]['late'] and not s['fight']


@cocotb.test()
async def test_debug_ports_and_a_phy(dut):
    """An SWD probe and its target beside an Ethernet station and a PHY; then
    a JTAG probe and its target beside an I2S source and a receiver."""
    h = await boot(dut)
    swd, mdio = fw('swd'), fw('mdio')
    n = len(swd.words)
    await h.load(swd.words)
    await h.load(mdio.at(n), n)
    await h.load([0] * 2 + [0x2000], 0x3e0)
    r, w = swd_request(0, 1, 0), swd_request(1, 0, 4)
    for e, role, pins, pc in ((1, I.B, 0x3210, 0), (3, I.B, 0x7654, n), (0, I.A, 0x3210, 0), (2, I.A, 0x7654, n)):
        await h.start(e, role, pins, pc)
    await h.send(1, [0x1477, 0x2ba0])
    await h.send(2, [0x508e, 0x9140, 0x608a, 0x610a])      # write register 3, read 2, read an absent PHY
    await h.send(0, [*swd_bits([1] * 8 + [0]), r, w, 0xbeef, 0xdead])
    got = await collect(h, (0, 1), 10)
    want = [0x100 | r, 0x201, 0x1477, 0x2ba0, 0x300, 0x100 | w, 0x201, 0xbeef, 0xdead, 0x300]
    assert got == {0: want, 1: want}, got
    eth = (await collect(h, (2,), 6))[2]
    assert eth == [0x1423, 0x9140, 0x1822, 0x2000, 0x9842, 0xffff], eth
    assert await h.read(1, 0x3e3) == [0x9140]
    assert not (await h.status())['fight']

    await h.stop()
    jtag, snd = fw('jtag'), fw('i2s')
    n = len(jtag.words)
    await h.load(jtag.words)
    await h.load(snd.at(n), n)
    await h.load([0x1041, 0x0643], 0x3fc)
    for e, role, pins, pc in ((1, I.B, 0x3210, 0), (3, I.B, 0x7654, n), (0, I.A, 0x3210, 0), (2, I.A, 0x7654, n)):
        await h.start(e, role, pins, pc)
    sound = [0x8001, 0x7ffe, 0x1234, 0xffff, 0x0000, 0xa5a5, 0, 0]
    await h.send(2, sound)
    await h.send(0, jtag_scan(0, 0x12345678, 32) + jtag_scan(1, 0xf, 4))
    got = await collect(h, (0,), 8)
    assert jtag_results(got[0]) == [(0, 32, 0x12345678, 0x06431041), (1, 4, 0xf, 1)], got
    got = await collect(h, (3,), 6)
    assert got[3][:6] == sound[:6], got
    assert not (await h.status())['fight']


@cocotb.test()
async def test_starved_host_is_told(dut):
    """Four engines that never wait leave the host no memory turn. It must learn that."""
    h = await boot(dut)
    await h.load(assemble('here: b here').words)
    await h.load([0x11111111, 0x22222222], 0x100)
    for e in range(3):
        await h.start(e, I.M)
    assert await h.read(2, 0x100) == [0x11111111, 0x22222222]      # one spare turn in four is plenty
    assert not (await h.status())['overrun']
    await h.start(3, I.M)
    await h.read(2, 0x100)
    assert (await h.status())['overrun']
    await h.stop()
    await h.read(1, 0x100)
    await h.status()
    assert await h.read(2, 0x100) == [0x11111111, 0x22222222]
    assert not (await h.status())['overrun']
