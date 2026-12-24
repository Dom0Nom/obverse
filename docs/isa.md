# Instruction set

Single source: [`obverse/isa.py`](../obverse/isa.py), used by the assembler, the
simulator and the checker. One instruction per engine every 4 clocks.

## State of an engine

| | |
|---|---|
| `r0`-`r3` | general, 16 bits |
| `d`, `e` | data registers, also shifted by beats |
| `c`, `p` | CRC value and polynomial |
| `t0`-`t3` | durations in clocks; `t3` is also the timeout |
| `n` | loop and repeat counter |
| `f` | flag: can be put on a wire and sampled |
| `z` | result of the last arithmetic or compare was 0 |
| `m` | sticky: a wire was not what a constant said. Cleared by `b.m`/`b.nm` |
| `x` | sticky: a wait timed out. Cleared by `b.x` |
| `run` | how many equal bits in a row (or ones), up to 15 |
| `role` | 0 A, 1 B, 2 M |
| `cfg`, `pins` | modes; pin number of each signal, 4 bits each |

## Beat

```
beat <signal>=<action> ... t<k> [@signal] [mid] [loop.n] [crc] [to] [stuff] [rep]
```

Actions: `a0 a1` constant, `ad a~d` next bit of `d` (or its inverse), `af` the
flag, `ae` next bit of `e`; the same with `b`. `z` nobody drives. A signal that
is not mentioned stays as it is.

The owner drives. Everyone samples: a constant is compared (`m`), `d` and `e`
shift, `f` is loaded.

| | |
|---|---|
| `t<k>` | duration register |
| `@signal` | begin when that signal has the level given (which must be `a0/a1/b0/b1`). The owner makes the level, the others wait |
| `mid` | sample in the middle, otherwise at the end (when the next beat starts) |
| `loop.n` | decrement `n`; unless it was 1, go back so that `n` instructions repeat, this one included |
| `crc` | data bits also enter the CRC |
| `to` | the wait may time out after `t3` clocks (sets `x`) |
| `stuff` | the data action carries a stuffed bit: checked, not stored |
| `rep` | the beat unit repeats this beat `n` times by itself |

A beat is accepted when the queue place is free. Beats cannot be predicated: they
are the part all roles share.

`pick a s1=v | s2=v -> label`: A continues below or jumps, depending on `f`.
Everyone else waits until one of two things happens on the wires and follows
(first condition: jump). `~` means "changes". This is how a controller tells the
others whether a transaction continues.

## Compute and control

Any of these may start with a role predicate such as `[a]` or `[bm]`.

| | |
|---|---|
| `mov add sub and or xor shl shr cmp not swp rd, rs` | `swp` and `not` leave `z` alone |
| `li addi andi xori cmpi rd, imm` | |
| `set <t0..t3 cfg pins role n f>, rs or imm` | |
| `ld rd, rs, imm` / `st` | low 16 bits of memory word `rs + imm`; takes two slots |
| `pull rd` / `push rd` | host queues; wait while empty or full |
| `has` | `f` = a word is waiting in the queue |
| `sync` | wait until all beats are done |
| `halt` | stop; the wires keep their levels |
| `b`, `b.f b.nf b.z b.nz b.m b.nm b.x label` | |
| `b.run k, label` | `run` is at least k |
| `djnz label`, `call label`, `ret` | one level of `call` |

Instructions that read or write a register a pending beat still changes wait for
it. Changing `t*`, `cfg`, `pins` or `role` waits until the beats are done.

## `cfg`

| Bits | Name | |
|---|---|---|
| 3:0 | | word width - 1 of `d` and `e` |
| 4 | `MSB` | most significant bit first |
| 5 | `NRZI` | a 0 toggles the line, a 1 keeps it |
| 6 | `STRETCH` | a target holds signal 0 low until its next beat is ready |
| 7 | `ARB` | a party that sends 1 and sees 0 on an open-drain signal becomes B |
| 8 | `RESYNC` | followers restart the bit timer at edges of signal 0 |
| 9 | `RUNANY` | `run` counts equal bits, otherwise ones |
| 13:10 | `OD_<signal>` | open drain |
| 14 | `PAIR` | `d` and `~d` are a differential pair; equal levels mean the end and set `f` |
| 15 | `HALVES` | `d`, `~d`, `e` are inverted in the first half of a beat (Manchester) |
| 15:14 | `CLOCKED` | both bits: only `e` is inverted, and it is not sampled, so `e` = all ones is a clock |

## Timing rules worth knowing

* Self-timed beats can be as short as 2 clocks. A follower needs paced beats of
  about 16 clocks to keep up.
* A beat without `mid` is sampled when the next one starts. Waiting for its data
  without queueing another beat waits forever; the checker reports this.
* With 40 clocks per bit there are 4 slots between a middle sample and the moment
  the next beat must be queued. `late` tells you that a beat came too late.

## Assembler

`python` only, no dependencies: `obverse.asm.assemble(text, NAME=value)`.
`.signals` names the four signals, `.param NAME value` sets a default that the
caller may override, `{expression}` is replaced before parsing, `CLK` is the
clock in Hz. `Program.words` goes to address 0, `Program.at(base)` anywhere else.
`.agree` tells the checker where a conversation begins and ends, or `none`.
