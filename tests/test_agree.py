"""The agreement checker accepts the shipped programs and rejects broken ones."""
import pytest
from util import *
from obverse.agree import Disagreement, Stuck, check

UART, SPI, I2C, CAN, USB = ((FW / f'{n}.obv').read_text() for n in ('uart', 'spi', 'i2c', 'can', 'usb'))


@pytest.mark.parametrize('name', sorted(p.stem for p in FW.glob('*.obv')))
def test_shipped_programs_agree(name):
    c = check(fw(name))
    assert c is None or c.states > 4


# (what goes wrong, program, text to replace, replacement)
BROKEN = [
    ('the listener counts nine data bits', UART,
     '        set n, 8\n', '        set n, 8\n        [b] set n, 9\n'),
    ('the talker skips the stop bit after a zero byte', UART,
     '        beat tx=ad t0 mid loop.1    ; data\n',
     '        [a] mov r1, d\n        beat tx=ad t0 mid loop.1\n        [a] cmpi r1, 0\n        [a] b.z next\n'),
    ('only the controller knows that this byte is the last', SPI,
     '        pick a sck={1-IDLE} | cs=1 -> amore\n', '        b.nf idle\n'),
    ('the target decides on its own address only', I2C,
     '        [b] set f, 0\n        cmpi r1, ADDR << 1\n        b.z ours\n        [b] set f, 1\n',
     '        [b] set f, 0\n        cmpi r1, ADDR << 1\n        b.z ours\n        [b] b idle\n'),
    ('the target does not look at the read/write bit', I2C,
     '        andi r1, 1\n        b.nz reads\n', '        andi r1, 1\n        [am] b.nz reads\n'),
    ('the controller stops reading without a NACK', I2C,
     '        [a] b.z rack\n        [a] set f, 1\n', '        [a] b.nz close\n'),
    ('the listener takes the length from its own register', CAN,
     '        mov r1, r0\n        cmpi r1, 0\n', '        [am] mov r1, r0\n        cmpi r1, 0\n'),
    ('the sender ignores its remote frame bit', CAN,
     '        b.nz crc\n        mov r1, r0', '        [bm] b.nz crc\n        mov r1, r0'),
    ('the sender does not insert stuff bits', CAN,
     '        b.run 5, stuff\n', '        [bm] b.run 5, stuff\n'),
    # these were real mistakes in this program, the second found only by the checker
    ('the next sender still believes the packet is over', USB,
     'ready:  set f, 0                    ; it still', 'ready:  nop                         ; it still'),
    ('a token out of turn makes the addressed device lose its place', USB,
     '        b.nz host                   ; only the host sends tokens\n', ''),
]


@pytest.mark.parametrize('what,text,old,new', BROKEN, ids=[b[0].replace(' ', '-') for b in BROKEN])
def test_broken_program_is_rejected(what, text, old, new):
    assert text.count(old) == 1
    with pytest.raises(Disagreement):
        check(assemble(text.replace(old, new)))


def test_waiting_for_a_sample_that_never_comes():
    """This one hung in simulation first: the mismatch flag of an end-sampled beat."""
    ps2 = (FW / 'ps2.obv').read_text()
    old = '        beat clk=a1 t2 @clk mid\n        b.m bad\n'
    assert ps2.count(old) == 1
    with pytest.raises(Stuck):
        check(assemble(ps2.replace(old, '        beat clk=a1 t2 @clk\n        b.m bad\n')))
