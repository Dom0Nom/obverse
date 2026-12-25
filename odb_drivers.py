# Put the last driver of every memory input right above its pin, before placement.
#
# The memory is only characterised for input edges faster than 0.38 to 0.6 ns, and
# one long detour of the router is enough to miss that. Left alone, the placer puts
# some of these drivers hundreds of micrometres away. Fixed here, they keep the wires
# to the memory short whatever happens around them, and the delay cells and the
# logic in front follow, because placement and repair see where they stand.
import re

import click
from reader import click_odb


@click.command()
@click.option("--pins", required=True, help="Regular expression for the memory's pins")
@click.option("--rows", default=4, help="How many cell rows above the memory may be used")
@click_odb
def place(reader, pins, rows):
    block = reader.block
    dbu = block.getDbUnitsPerMicron()
    memory, = [i for i in block.getInsts() if i.getMaster().isBlock()]
    box = memory.getBBox()
    drivers = []
    for it in memory.getITerms():
        name = it.getMTerm().getName()
        if not re.fullmatch(pins, name):
            continue
        out = it.getNet().getFirstOutput()
        assert out is not None and "_buf_" in out.getInst().getMaster().getName(), f"{name} is not driven by a buffer"
        assert len(it.getNet().getITerms()) == 2, f"{name} shares its driver"
        r = it.getBBox()
        drivers.append(((r.xMin() + r.xMax()) // 2, name, out.getInst()))
    assert drivers, "no pin matches"
    above = [r for r in block.getRows() if r.getBBox().yMin() >= box.yMax()
             and r.getBBox().xMin() <= box.xMin() and r.getBBox().xMax() >= box.xMax()]
    above = sorted(above, key=lambda r: r.getBBox().yMin())[:rows]
    assert len(above) == rows, "no rows above the memory"
    free = [r.getBBox().xMin() for r in above]
    worst = 0
    for x, name, inst in sorted(drivers, key=lambda d: d[:2]):
        width = inst.getMaster().getWidth()
        best = None
        for k, row in enumerate(above):
            site, left = row.getSite().getWidth(), row.getBBox().xMin()
            at = max(left + round((x - width / 2 - left) / site) * site, free[k])
            away = abs(at + width // 2 - x) + row.getBBox().yMin() - box.yMax()
            if best is None or away < best[0]:
                best = away, k, at, site
        away, k, at, site = best
        inst.setOrient(above[k].getOrient())
        inst.setLocation(at, above[k].getBBox().yMin())
        inst.setPlacementStatus("FIRM")
        free[k] = at + width + 2 * site
        worst = max(worst, away)
        print(f"[INFO] {name}: {inst.getName()} at {at / dbu:.2f}, {above[k].getBBox().yMin() / dbu:.2f}")
    print(f"[INFO] {len(drivers)} drivers fixed above {memory.getName()}, none further than {worst / dbu:.1f} um from its pin")


if __name__ == "__main__":
    place()
