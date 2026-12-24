"""Replays a recorded chip on the RTL and compares every register each clock."""
import os
import pathlib
import shutil
import subprocess

ROOT = pathlib.Path(__file__).parent.parent
BIN = pathlib.Path(os.environ.get('OSS', '/mnt/fast/asic/oss-cad-suite/bin'))
# (field, bits) from most to least significant; tests/tb_replay.v packs the same list
FIELDS = [('pc', 10), ('on', 1), ('role', 2), ('cfg', 16), ('n', 16), ('f', 1), ('m', 1), ('x', 1), ('z', 1),
          ('late', 1), ('mem2', 1), ('nxt_v', 1), ('cur_v', 1), ('cnt', 16), ('mcnt', 16), ('sampled', 1),
          ('armed', 1), ('acnt', 3), ('waiting', 1), ('early', 1), ('lvl', 1), ('run', 4), ('last', 1), ('out', 4),
          ('oe', 4), ('flip', 4), ('rep', 8), ('hold', 1), ('sin', 4), ('snap', 4)] + [(f'r{i}', 16) for i in range(8)]
WIDTH = sum(b for _, b in FIELDS)


def pack(s):
    s = dict(s, nxt_v=s['nxt'] is not None, cur_v=s['cur'] is not None, **{f'r{i}': v for i, v in enumerate(s['r'])})
    v = 0
    for k, b in FIELDS:
        v = v << b | int(s[k])
    return v


def build(verilator=True):
    """Verilator for speed; Icarus (ICARUS=1) to see unknown values."""
    out = ROOT / ('runs/vl/replay' if verilator else 'runs/replay.vvp')
    srcs = [ROOT / 'tests/tb_replay.v', *sorted((ROOT / 'src').glob('obv_*.v'))]
    if not out.exists() or any(s.stat().st_mtime > out.stat().st_mtime for s in srcs):
        out.parent.mkdir(parents=True, exist_ok=True)
        if verilator:
            subprocess.run([BIN / 'verilator', '--binary', '--timing', '-O3', '-Wno-fatal', '-Wno-WIDTH', '-Wno-lint',
                            '-Wno-style', '--top-module', 'tb', '-CFLAGS', '-O2', '-j', '2', '--Mdir', out.parent,
                            '-o', 'replay', *srcs], check=True, stdout=subprocess.DEVNULL)
        else:
            subprocess.run([BIN / 'iverilog', '-g2005-sv', '-Wall', '-Wno-timescale', '-o', out, *srcs], check=True)
    return [out] if verilator else [BIN / 'vvp', out]


def check(chip, d):
    d.mkdir(parents=True)
    (d / 'mem.hex').write_text('\n'.join(f'{w:08x}' for w in chip.image))
    with open(d / 'stim.txt', 'w') as f:
        for ev, st, pv, poe in chip.log:
            g = ev['go']
            go = 0 if g is None else 1 << 30 | g[0] << 28 | g[1] << 26 | g[2] << 10 | g[3]
            pu = 0 if ev['push'] is None else 1 << 18 | ev['push'][0] << 16 | ev['push'][1]
            po = (0 if ev['pop'] is None else 4 | ev['pop']) | ev['stop'] << 3
            f.write(f"{ev['wires']:x} {go:x} {pu:x} {po:x} {pv & poe:x} {poe:x} {sum(1 << i for i, s in enumerate(st) if s):x} " +
                    ' '.join(f'{pack(s):x}' if s else '0' for s in st) + '\n')
    r = subprocess.run([*build(not os.environ.get('ICARUS')), f'+dir={d}'], capture_output=True, text=True)
    if 'REPLAY OK' not in r.stdout:
        raise AssertionError('RTL differs from the model\n' + explain(r.stdout) + r.stdout[-1500:] + r.stderr[-500:])
    shutil.rmtree(d)


def explain(out):
    msg = ''
    for line in out.splitlines():
        if line.startswith('DIFF'):
            _, cyc, eng, got, want = line.split()
            if 'x' in got:
                msg += f'cycle {cyc} engine {eng}: unknown bits {got}\n'
                continue
            got, want, pos = int(got, 16), int(want, 16), WIDTH
            for k, b in FIELDS:
                pos -= b
                g, w = got >> pos & (1 << b) - 1, want >> pos & (1 << b) - 1
                if g != w:
                    msg += f'cycle {cyc} engine {eng}: {k} rtl {g:x} model {w:x}\n'
    return msg


if __name__ == '__main__':
    build(not os.environ.get('ICARUS'))
