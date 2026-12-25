# Architecture

## The idea

A protocol specification describes a conversation: who pulls which wire when,
and what the others conclude. Protocol engines usually make you translate that
into one program for the controller, a different one for the target and a third
for an analyser. The three then have to be kept consistent by hand.

Obverse executes the conversation itself. Two rules make that work:

1. **Every wire action names its owner.** `sda=ad` means "party A puts its next
   data bit on sda". An engine performs actions whose owner matches its `role`,
   releases the wire for the others, and checks or samples what it sees.
2. **Everyone samples, the sender included.** The value that lands in a register
   is the value that was on the wire. After a byte has crossed, all parties hold
   it, so it is *common knowledge* and they can all branch on it.

What only one party knows (its next byte, whether it has data, whether an address
is its own) must cross the wire before the others may depend on it. Real protocols
are built like this: an ACK bit, a STOP condition, a token. The agreement
checker (docs/verification.md) enforces it on programs.

Compute and control instructions carry a role predicate (`[a]`, `[b]`, `[am]` ...)
for work that only one party does, such as fetching the next byte to send.

## Blocks

```
 host SPI --- obv_host --+--> tx queues (4 x 16 words) --> +----------+
                         +<-- rx queues (4 x 16 words) <-- | engine 0 |--+
                         +--> start / stop / status        | engine 1 |  |  pads
                         |                                 | engine 2 |--+--------- 16 pins
                         +--> memory port ---- SRAM -----> | engine 3 |  |
                              (spare turns)   1024 x 32    +----------+--+
```

* `src/obv_engine.v`: registers, instruction execution, and the beat unit.
* `src/obv_core.v`: four engines in a barrel, memory pipeline, queues, pads.
* `src/obv_host.v`: the SPI command port.
* `src/project.v`: Tiny Tapeout top level with the SRAM macro.

### Barrel

Engine *t* executes one instruction when `clock mod 4 == t`, so an engine has a
slot every 4 cycles (67 ns). Fetch goes through the SRAM and two registers and
returns exactly in time for the next slot. There is no pipeline hazard, no cache
and no branch penalty: the timing of a program can be read off its text.

An engine that is waiting does not need to fetch. Only then may the host use the
memory turn. **Host traffic therefore never delays an instruction**, which is
proved formally. The host can load a program for one engine while three others
are in the middle of a transaction.

### Beat unit

A *beat* is a stretch of time in which up to four wires have a defined state.
Instructions queue beats; the beat unit works on them in every clock, apart from
the instruction slots. That is what gives cycle-exact edges in spite of a
4-cycle slot. One beat is running and one can wait behind it.

A beat can

* last a fixed time (one of four duration registers), or begin when a *pacing*
  wire reaches a level: its owner makes the edge, everybody else waits for it;
* sample at its middle (`mid`) or at its end;
* feed the CRC register, count equal bits, check constants (sticky flag `m`);
* repeat itself up to 255 times without an instruction (`rep`).

The unit compensates for its own latency. Five cycles pass between deciding on an
output and seeing it come back through the input synchroniser (`LAT`). Observers
load their timers with that much less, so both ends measure from the same edge.

Mode bits in `cfg` cover what cannot be done in software at speed: bit order and
width, NRZI, bit-stuffing support, resynchronising on edges, open drain per
signal, clock stretching, arbitration, differential pairs with an end marker,
half-bit inversion (Manchester), and a self-running clock.

### Pads

Each engine has four logical signals, mapped to any of the 16 pins by `pins`.
Pins 0-7 are bidirectional, 8-11 are outputs that are read back inside the chip,
12-15 are inputs. Several engines may share a pin; a 0 wins over a 1, as on an
open-drain bus, and driving both levels at once sets the sticky `fight` flag.
Read-back is what lets engines on one chip talk to each other.

### Around the memory

The SRAM sits in the lower left corner with its pins facing the logic. Four
things keep it honest: its supplies are connected by a step of our own after the
power grid, no signal may cross it, every input passes two delay cells and a
strong buffer, because it wants its inputs held up to 1 ns after the clock and its
input edges faster than 0.6 ns (0.38 ns in the fast corner), and those buffers are
fixed right above its pins. [verification.md](verification.md) tells how each
was learned.

## Decisions and what they cost

| Decision | Reason | Cost |
|---|---|---|
| 32-bit instructions | A beat names four actions, a duration, pacing, sampling and a loop in one word | Half as many instructions as with 16 bits; programs are 14 to 176 words, so 1024 is plenty |
| One SRAM, no register file macro | One memory port shared by a barrel is simple to prove correct | One instruction per engine every 4 cycles |
| Interpreted edges, not a shifter per protocol | Any wire can be data, clock or select, in any role | Role-dual SPI ends at 1.8 MHz. `spifast` uses the self-running clock instead |
| Everyone samples | Common knowledge, self test, arbitration for free | Two extra register stages in the loop: `LAT` = 5 |
| Queues of 16 words | A slow SPI host can serve four engines | About 0.15 mm², a third of the logic |
| No interrupts | Status pins (`RX_READY`, `FAULT`, `RUNNING`) and a 6-byte status read | The host polls or watches a pin |

## Limits

* A follower needs about 16 cycles per half clock, so as SPI target it is limited
  to about 1.8 MHz, and as MDIO PHY to about 0.75 MHz.
* 10BASE-T is transmit only: receiving needs clock recovery at 6 cycles per bit,
  faster than the instruction slots.
* A conversation uses four signals per engine. Wider buses need several engines.
* The program memory is volatile and lost when the design is deselected.
