#!/usr/bin/env python3
"""Open the gaps in the memory macro's outline that hold no metal.

IHP's LEF blocks Metal4 between the macro's VDD! and VDDARRAY! pins, which lie
end to end in the same columns. Our power stripes cross those gaps, and since
LibreLane 3.1.0 the power grid check takes such a crossing for a short. This
removes the blockage of a gap only if IHP's GDS has no Metal4 there, and stops
otherwise. Nothing else in the LEF changes, and the GDS is used as it is.

usage: memory_outline.py PDK_SRAM_DIR [OUT_DIR]      (needs klayout)
"""
import pathlib
import re
import sys

import klayout.db as db

NAME = 'RM_IHPSG13_1P_1024x32_c2_bm_bist'
METAL4 = 50                  # GDS layer; drawing, pin and other data types
SPACE = 0.21                 # um, the LEF's own Metal4 spacing


def rects(lines):
    """(line number, owner, layer, box) of every RECT."""
    owner = layer = None
    for n, line in enumerate(lines):
        w = line.split()
        if w[:1] == ['PIN']:
            owner = w[1]
        elif w[:1] == ['OBS']:
            owner = 'OBS'
        elif w[:1] == ['LAYER']:
            layer = w[1]
        elif w[:1] == ['RECT']:
            yield n, owner, layer, tuple(map(float, w[1:5]))


def main(pdk, out='macro'):
    pdk = pathlib.Path(pdk)
    lines = (pdk / f'lef/{NAME}.lef').read_text().splitlines(keepends=True)
    height = float(re.search(r'SIZE \S+ BY (\S+)', ''.join(lines)).group(1))
    m4 = [r for r in rects(lines) if r[2] == 'Metal4']
    pin = lambda name: {(b[0], b[2]): b for _, o, _, b in m4 if o == name and b[3] - b[1] < height}
    low, high = pin('VDD!'), pin('VDDARRAY!')
    assert low and low.keys() == high.keys(), 'supply pins are not end to end'
    gaps = [db.DBox(x0, low[x0, x1][3], x1, high[x0, x1][1]) for x0, x1 in low]
    bars = [(n, db.DBox(*b)) for n, o, _, b in m4 if o == 'OBS' and b[3] - b[1] < height]
    assert len(bars) == len(gaps) and all(any(g.inside(db.DBox(b.left, g.bottom, b.right, g.top))
                                              for _, b in bars) for g in gaps), 'unexpected blockages'

    layout = db.Layout()
    layout.read(str(pdk / f'gds/{NAME}.gds'))
    top = layout.cell(NAME)
    metal = db.Region()
    for info in layout.layer_infos():
        if info.layer == METAL4:
            metal.insert(top.begin_shapes_rec(layout.layer(info)))
    assert not metal.is_empty(), 'no Metal4 found at all: wrong layer?'
    # The pins themselves end at the gap; look between them, and beside it.
    zone = db.Region([db.DBox(g.left - SPACE, g.bottom + 0.001, g.right + SPACE, g.top - 0.001)
                      .to_itype(layout.dbu) for g in gaps])
    found = (metal & zone).merged()
    # Ground columns run past the gaps outside the spacing distance.
    if not found.is_empty():
        sys.exit(f'{found.count()} Metal4 shapes in the gaps, e.g. {found[0].bbox().to_dtype(layout.dbu)}')

    drop = {n for n, _ in bars}
    dest = pathlib.Path(out) / f'{NAME}.lef'
    dest.write_text(''.join(l for n, l in enumerate(lines) if n not in drop))
    print(f'{len(gaps)} gaps free of Metal4; removed {len(drop)} blockages; wrote {dest}')


if __name__ == '__main__':
    main(*sys.argv[1:])
