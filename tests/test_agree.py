"""The agreement checker accepts the shipped programs and rejects broken ones."""
import pytest
from util import *
from obverse.agree import Disagreement, check

UART, SPI, I2C, CAN = ((FW / f'{n}.obv').read_text() for n in ('uart', 'spi', 'i2c', 'can'))


@pytest.mark.parametrize('name', ('uart', 'spi', 'i2c', 'can'))
def test_shipped_programs_agree(name):
    assert check(fw(name)).states > 10


# (what goes wrong, program, text to replace, replacement)
BROKEN = [
    ('the listener counts nine data bits', UART,
     '        set n, 8\n', '        set n, 8\n        [b] set n, 9\n'),
    ('the talker skips the stop bit after a zero byte', UART,
     '        beat tx=ad t0 mid loop.1    ; data\n',
     '        [a] mov r1, d\n        beat tx=ad t0 mid loop.1\n        [a] cmpi r1, 0\n        [a] b.z next\n'),
    ('only the controller knows that this byte is the last', SPI,
     '        pick a sck=1 | cs=1 -> amore\n', '        b.nf idle\n'),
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
]


@pytest.mark.parametrize('what,text,old,new', BROKEN, ids=[b[0].replace(' ', '-') for b in BROKEN])
def test_broken_program_is_rejected(what, text, old, new):
    assert text.count(old) == 1
    with pytest.raises(Disagreement):
        check(assemble(text.replace(old, new)))
