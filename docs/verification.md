# Verification

The question behind every check here is "what would have to be wrong for this to
pass anyway?" So nothing is compared only with itself.

| Layer | Compared with | Command |
|---|---|---|
| Programs | wire models written from the specifications, which do not use Obverse code | `pytest tests` |
| Programs | each other, in all three roles at once | same |
| Programs | all data values and paths, symbolically | `python -m obverse.agree fw/x.obv` |
| Verilog | the Python model: pads and the full engine state, every clock | `RTL=1 pytest tests` |
| Verilog | the same with unknown values (x) in play | `ICARUS=1 RTL=1` |
| Memory pipeline, drive rules, queues | formal properties, by induction | `sby -f formal/proofs.sby` |
| The proofs | ten deliberately broken designs, which must fail | `tools/formal-mutants` |
| The checker | programs with one instruction given to the wrong roles, then simulated | `tools/mutate.py` |
| Whole chip | its own pins, through the SPI host port | `make -C test` |
| Routed netlist | the same pin-level tests with the foundry's cell models | `make -C test GATES=yes` |
| Routed netlist with all delays | the same tests; setup and hold checked at every flip-flop and at the memory | `tools/delays.py`, `make DELAYS=` |
| Layout | the foundry's design rules, the netlist (LVS), timing in three corners | `gds` workflow |

## Lockstep

`obverse/sim.py` is a cycle-exact model written before the Verilog. When a test
runs with `RTL=1`, everything that went into the simulated chip is replayed on
`obv_core`, and pads and all 255 state bits of each engine are compared after
every clock. During the replay the host reads memory whenever it is let in, which
must not change anything.

Random programs (`tests/test_random.py`) run on all four engines with random
wires, restarts and stops. They mean nothing as protocols, and so reach
combinations no protocol uses.

## The agreement checker

Simulation shows that the roles stay together for the data that was tried.
`obverse/agree.py` runs a program as A, B and M side by side on symbolic data. At
each wire instruction all three must have arrived at the same one. A private
value (a word from the host, a predicated computation) is a set of unknown bits.
A bit that crosses the wire becomes the same unknown for all who sampled it.
Branching on an unknown splits the search. If a role branches on something the
others cannot know, some path leaves them at different instructions, and the
checker prints how it got there.

All shipped conversations pass, from 12 situations for the UART to about 50,000
for USB. What it found while the programs were written:

* USB: a turn counter in the device could grow until its number no longer fitted.
* USB: a token arriving out of turn made the addressed device lose its place.
* PS/2: a wait for a sample that is only taken when the next beat begins. It had
  hung in simulation, and the checker now reports the whole class.

Is the checker itself right? `tools/mutate.py` gives each compute and control
instruction to every other combination of roles, asks the checker, and
simulates the result with random data. A program it accepts must never be seen
to disagree. Over 630 variants of the UART, SPI and I2C programs: 469 were accepted
and none of them disagreed; 116 were rejected, 92 of which also disagreed in the
simulation; 9 could not be decided. The other 36 only gave a duration to other
roles, which the checker does not judge (6 of them did disagree).

It does **not** cover: whether every role is ready in time, damaged wires, or
durations (`set t0` for one role only is legal and common). It assumes that a
timeout is seen by all. Those are tested by simulation only.

## Proofs

For the RTL as synthesised, for all inputs, any memory contents and unlimited time
(k-induction, a few seconds each):

* **Host traffic cannot disturb a program.** In every slot an engine executes the
  word memory holds at its `pc`. The only assumption is that nobody overwrites
  the instruction an engine is standing on.
* Loads deliver the addressed word exactly when needed; an acknowledged host
  access really happened, with the host's address and data.
* **A sniffer cannot disturb a bus.** An engine started as M enables no output,
  whatever its program and whatever is on the wires, unless the program itself
  changes the role.
* No action belongs to both A and B. Open-drain signals are never driven high.
  After the host's stop an engine drives nothing.
* Queues deliver every word once, unchanged and in order, and never overflow.

The first version of these proofs let two of the ten broken designs through. The
properties were too weak and were extended. Writing the proofs also exposed two
corner cases in the design (a start during reset, a role that does not exist),
which were removed instead of assumed away.

## Bugs worth telling

* **A lost word.** The host port took a word from the queue when it prepared its
  high byte, before knowing whether the host would clock it out. If the queue grew
  between two transfers, a word vanished. Found by reading, now a pin-level test.
* **A too fast I2C clock.** All minimum times of the specification were met, so
  the reference model was content, yet the clock ran at 461 kHz: the maximum
  frequency is a separate limit. The model checks it now.
* **Agreement is not correctness.** The first I2S program dropped word select
  without a clock edge before it. All three roles agreed and an independent receiver
  missed the first sample. That is why both kinds of check exist.
* **An instant timeout.** A wait expired at once if the queue had been empty
  before. Model and RTL agreed, being built from the same idea. The USB model
  found it.

## The layout

| Check | Result |
|---|---|
| Tiny Tapeout precheck, including the KLayout design rule deck | 10 of 10 pass |
| Routing, antennas, LVS | no errors |
| Setup and hold, slow, typical and fast corner, extracted wires | no violations |
| Supply | every shape connected, 0.03 % estimated drop |
| Pin-level tests on the routed netlist | pass |
| Slew at the memory's inputs | inside the range it is characterised for, in all three corners |
| Slew and load elsewhere | no pin above the 2.5 ns limit, no output above its rated load, in all three corners |
| Fanout | 3 outputs drive 9 inputs where 8 are advised |

The last line is a guideline: slew and load, which it stands for, are inside their
limits at those three outputs too.

The build log also contains "Check connectivity failed" for both supplies. That
check runs before the step that connects the memory's supply. The check on the
finished layout passes.

### Simulated with its delays

Static timing analysis trusts its constraints. As a second opinion the pin-level
tests also run on the routed netlist with the extracted delay of each of its
44,000 cell outputs and 92,000 wires, in the slow and in the fast corner. `tools/delays.py`
writes them into the netlist, always taking the slowest (or quickest) arc through
a cell. Flip-flops and memory inputs stop the simulation if data moves inside
their setup or hold window.

It can fail: a clock of 100 instead of 60 MHz and a clock tree with every second
branch 0.6 ns late are both caught. A single late branch was not: only paths that
the tests use are seen, which is why this adds to the static analysis and does not
replace it.

### What the first builds got wrong

* **Shorts that were not there.** The outline IHP ships for the memory (LEF)
  marks 32 gaps between its two supplies as metal, and the power check reported a
  short in each. `tools/memory_outline.py` looks into the real layout (GDS), proves
  that the gaps are empty and writes an outline without them. It stops if it finds
  metal.
* **Shorts that were.** The same outline leaves strips open across the memory. The
  router ran signals through them and into the supply. In one build all twelve
  remaining errors were the clock. That layer is now closed to signals over the
  memory.
* **Weak drivers at the memory.** The tool fixes hold times by inserting delay
  cells, and did so last, directly at the memory's inputs. Their edges were slower
  than the memory is characterised for. The delays are now part of the design and
  end in strong buffers (`obv_hold` in `src/project.v`).
* **Detours.** The first layout that passed every check still had 130 pins with
  edges slower than the 2.5 ns limit, the worst 5 ns, and 69 overloaded outputs.
  The router had led long nets two to three times as far as planned, too much for
  one small driver. Long nets are now split every 400 µm before routing, and the
  router may plan with more of each layer. That removed all of them, a fifth of the
  wiring, and added 4 ns of setup slack. Repairing after routing had been tried
  first: it left more slow edges and broke a hold time.
* **Strong buffers in the wrong place.** With other settings the placer put a
  memory driver 300 µm from its pin, and the edge was too slow again.
  `odb_drivers.py` now fixes all 44 of them in the rows above the memory, at most
  20 µm from their pins.

## Not verified

* Silicon. The chip has not been made.
* Real pads, pull-ups and cables. The models use ideal wires, some with delays and
  clock errors.
* The program models cover what the tests ask of them, not whole standards. See
  "What they leave out" in [programs.md](programs.md).
