import os
import pathlib
from obverse import isa as I
from obverse.asm import assemble
from obverse.sim import Bus, Chip

FW = pathlib.Path(__file__).parent.parent / 'fw'


def fw(name, **params):
    return assemble((FW / f'{name}.obv').read_text(), **params)


RECORDED = []


def chips(prog, roles, pins=0x3210):
    out = []
    for r in roles:
        c = Chip()
        c.load(prog)
        if os.environ.get('RTL'):
            c.log = []
            c.image = list(c.mem)
            RECORDED.append(c)
        c.go(0, 0, r, pins)
        out.append(c)
    return out


def tx(c, *w): c.feed[0].extend(w)
def rx(c): return c.got[0]
