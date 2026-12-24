import pathlib
from obverse import isa as I
from obverse.asm import assemble
from obverse.sim import Bus, Chip

FW = pathlib.Path(__file__).parent.parent / 'fw'


def fw(name, **params):
    return assemble((FW / f'{name}.obv').read_text(), **params)


def chips(prog, roles, pins=0x3210):
    out = []
    for r in roles:
        c = Chip(depth=4096)
        c.load(prog)
        c.go(0, 0, r, pins)
        out.append(c)
    return out


def tx(c, *w): c.eng[0].tx.extend(w)
def rx(c): return list(c.eng[0].rx)
