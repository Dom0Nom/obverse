"""Assembler, with the agreement checker (docs/verification.md).

  beat scl=a1 sda=ad t1 @scl mid loop.2 crc to stuff rep
  pick a sda~ | scl=0 -> label        [ab] li r0, 5        b.f label
rep repeats the beat n times without further instructions.
Loop counts are how many instructions to go back, this one included, minus 1.
"""
import re
from . import isa as I
from .clock import CLOCK_HZ


class AsmError(Exception):
    pass


def num(s, env):
    try:
        return int(eval(s, {'__builtins__': {}}, env))
    except Exception as e:
        raise AsmError(f'bad value {s!r}: {e}')


class Program:
    def __init__(self, words, labels, lines, signals, agree=None):
        self.words, self.labels, self.lines, self.signals = words, labels, lines, signals
        self.agree = agree          # how to check it (obverse/agree.py)

    def at(self, base):
        """The words for loading at another address (jump targets move along)."""
        return [w + base if w >> 30 in (1, 3) else w for w in self.words]


def assemble(text, **params):
    env = {k: getattr(I, k) for k in ('MSB', 'NRZI', 'STRETCH', 'ARB', 'RESYNC', 'RUNANY', 'PAIR', 'HALVES', 'CLOCKED')}
    env['CLK'] = CLOCK_HZ
    sig, labels, items, agree = {}, {}, [], None
    for ln, raw in enumerate(text.splitlines(), 1):
        s = re.sub(r'\{(.+?)\}', lambda m: str(num(m[1], env)), raw.split(';')[0]).strip()
        if not s:
            continue
        if s.startswith('.signals'):
            sig = {n: i for i, n in enumerate(s.split()[1:])}
            env.update({'OD_' + n: 1 << (10 + i) for n, i in sig.items()})
        elif s.startswith('.agree'):        # .agree from <label> until <label> [reg=value]
            agree = s.split()
        elif s.startswith('.param'):
            _, n, v = s.split(None, 2)
            env[n] = params[n] if n in params else num(v, env)
        else:
            m = re.match(r'(\w+):\s*(.*)', s)
            if m:
                if m[1] in labels:
                    raise AsmError(f'line {ln}: label {m[1]} defined twice')
                labels[m[1]], s = len(items), m[2]
            if s:
                items.append((ln, s))
    env.update(labels)
    words = []
    for pc, (ln, s) in enumerate(items):
        try:
            words.append(_one(s, sig, env))
        except (AsmError, KeyError, ValueError) as e:
            raise AsmError(f'line {ln}: {s}: {e!r}')
    if agree and agree[1] == 'none':        # engines that share wires but not a conversation
        agree = 'none'
    elif agree:
        agree = dict(entry=labels[agree[2]], stop=[labels[agree[4]]],
                     assume={k: num(v, env) for k, v in (a.split('=') for a in agree[5:])})
    return Program(words, labels, [i[0] for i in items], sig, agree)


def _one(s, sig, env):
    pred = 7
    m = re.match(r'\[([abm]+)\]\s*(.*)', s)
    if m:
        pred, s = sum(1 << 'abm'.index(c) for c in set(m[1])), m[2]
    op, _, rest = s.partition(' ')
    if op == 'beat':
        if pred != 7:
            raise AsmError('beats are common to every role and cannot be predicated')
        acts, t, kw = [0] * 4, None, {}
        for w in rest.split():
            if '=' in w:
                n, a = w.split('=')
                acts[sig[n]] = I.ACTIONS[a]
            elif w[0] == '@':
                kw['pace'] = sig[w[1:]]
            elif re.fullmatch(r't[0-3]', w):
                t = int(w[1])
            elif w.startswith('loop.'):
                kw['back'] = int(w[5:]) - 1
            elif w in ('mid', 'crc', 'to', 'stuff', 'rep'):
                kw[w] = 1
            else:
                raise AsmError(w)
        if t is None:
            raise AsmError('beat needs a duration')
        if 'pace' in kw and acts[kw['pace']] & 7 not in (I.V0, I.V1):
            raise AsmError('the pacing signal needs a constant level with an owner')
        return I.beat(acts, t, **kw)
    if op == 'pick':
        m = re.fullmatch(r'([ab]) (\w+)(~|=0|=1) \| (\w+)(~|=0|=1) -> (\w+)', rest)
        v = {'=0': 0, '=1': 1, '~': 2}
        return I.pick('ab'.index(m[1]), sig[m[2]], v[m[3]], sig[m[4]], v[m[5]], env[m[6]])
    if op == 'b' or op.startswith('b.') or op in ('call', 'ret', 'djnz'):
        c = {'b': 'al'}.get(op, op[2:] if op.startswith('b.') else op)
        a = [x.strip() for x in rest.split(',')] if rest else []
        k = num(a.pop(0), env) if c == 'run' else 0
        return I.control(c, env[a[0]] if a else 0, k, pred)
    a = [x.strip() for x in rest.split(',')] if rest else []
    R = I.REGS
    if op == 'set':
        if a[1] in R:
            return I.compute('set', I.SPECIAL[a[0]] & 7, R[a[1]], I.SPECIAL[a[0]], pred)
        sp = I.SPECIAL[a[0]]
        return I.compute('seti', sp & 7, sp >> 3, num(a[1], env), pred)
    if op in ('li', 'addi', 'andi', 'xori', 'cmpi'):
        return I.compute(op, R[a[0]], 0, num(a[1], env), pred)
    if op in ('ld', 'st'):
        return I.compute(op, R[a[0]], R[a[1]], num(a[2], env) if len(a) > 2 else 0, pred)
    if op in ('pull', 'push'):
        return I.compute(op, R[a[0]], 0, 0, pred)
    if op in ('sync', 'halt', 'nop', 'has'):
        return I.compute(op, pred=pred)
    return I.compute(op, R[a[0]], R[a[1]], 0, pred)
