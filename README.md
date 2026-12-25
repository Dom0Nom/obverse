![](../../workflows/gds/badge.svg) ![](../../workflows/docs/badge.svg) ![](../../workflows/test/badge.svg)

# Obverse: one program for both ends of the wire

Obverse is a protocol processor for the Jane Street ASIC competition on Tiny
Tapeout (IHP SG13CMOS5L, 8x4 tiles, 60 MHz). It has four engines, 1024 words of
shared program memory and 16 protocol pins, and it is programmed over SPI.

Its programs describe **the conversation on the wire, not one side of it**. A
register called `role` decides which part an engine performs. The same words in
memory make it an I2C controller, an I2C target, or a sniffer that decodes both:

```
bit:  beat scl=a0 t2 @scl          ; A pulls the clock low; everyone else waits for that
      beat sda=ad t0               ; A puts the next bit of its d register on the wire
      beat scl=a1 t1 @scl loop.3   ; A releases the clock; everyone samples sda into d
```

`a0` reads "party A makes this wire 0". If you are A, you drive it. If you are
not, you wait for it and check it. After the loop **every party holds the same
byte in `d`**, because every party, the sender included, took it from the wire.
From there on they branch the same way and stay in step for the whole transaction.

![An I2C read: SCL and SDA coloured by who pulls them low, and the identical words that controller, target and sniffer report](docs/i2c.svg)

*Drawn from a simulation by `tools/wave.py`.*

What follows from that one idea:

* **One program instead of three.** Controller, target and monitor of a protocol
  cannot drift apart, because there is only one text.
* **The chip can test itself.** Start engine 0 as A, engine 1 as B and engine 2
  as M on the same pins and it holds the conversation with itself, on silicon,
  with no other hardware.
* **Roles can change in mid-conversation.** A CAN node that loses arbitration
  becomes a receiver within the bit; in USB the role follows whoever sends the
  current packet.
* **Agreement can be proved.** `python -m obverse.agree fw/i2c.obv` explores every
  path of a program for all data values and shows that the parties can never
  expect different things on the wire. It found two bugs in the USB program
  that simulation had not.

## What it speaks

| Program | Protocol | Roles that work | Checked against |
|---|---|---|---|
| `uart` | UART 8N1, to 7.5 Mbaud between engines | A, B, M | sender (2 % clock error) and receiver models |
| `spi`, `spi13` | SPI modes 0 to 3, full duplex, to 1.8 MHz | A, B, M | device model; controller model for mode 0 |
| `spifast` | SPI mode 0 controller, 15 MHz reading, 30 MHz writing | A | flash model |
| `i2c` | I2C 100 and 400 kHz, stretching, repeated START | A, B, M | bus monitor and target model |
| `can` | CAN 2.0A, 250 kbit/s, arbitration, stuffing, CRC, retry | any node | bus model |
| `usb` | USB low speed: SETUP, IN, OUT, NAK, CRC16 | host, device, M | packet model |
| `eth10tx` | 10BASE-T frames, transmit only, two engines | A+B | receiver model |
| `jtag` | JTAG: data and instruction scans, IDCODE, BYPASS | probe, device, M | two-device chain |
| `swd` | Serial Wire Debug with parity and WAIT | probe, port, M | port model |
| `mdio` | MDIO, clause 22 | station, PHY, M | PHY and station models |
| `i2s` | I2S, 16 bit, a steady 46.9 kHz clock | source, receiver, M | receiver model |
| `onewire` | 1-Wire with a DS18B20: reset, ROM, scratchpad, CRC8 | A, B, M | master and thermometer models |
| `ps2` | PS/2 device frames | A, B | host and device models |
| `ws2812` | WS2812 light strips | A, B | strip model |
| `dmx` | DMX512 with break and mark | A, B, M | console and fixture models |

MDIO, I2S and DMX512 were chosen and written after the hardware was finished and
needed no change to it. They took 25 to 60 instructions each.
[docs/programs.md](docs/programs.md) lists the words each program exchanges with
the host, and what each leaves out.

## Status

Done, from the RTL to a layout that passes every check: the GDS build, all ten
checks of the Tiny Tapeout precheck, and the pin-level tests on the routed gate
netlist. The three badges above are those runs. What has not been tried is
silicon.

![The layout: the memory at the lower left, the four engines and their queues around it](docs/layout.jpg)

| | |
|---|---|
| Die | 8x4 tiles, 1724 x 711 µm |
| Standard cells | 0.678 mm² with all buffers, 63 % of the free area; 4221 flip-flops |
| Memory | one 1024 x 32 IHP SRAM macro, 0.140 mm² |
| Wiring | 2.1 m, no design rule, antenna or LVS errors, no slow edges or overloaded outputs |
| Setup slack at 60 MHz (16.6 ns) | 7.0 ns at 1.08 V and 125 °C, 10.4 ns typical |
| Hold slack, worst corner | 0.08 ns beyond the 0.25 ns clock uncertainty and 5 % derate already taken off |
| Power, estimated | 24 mW typical |

## Try it

```sh
pip install pytest cocotb==2.0.1            # and iverilog, verilator, yosys + sby
python -m pytest tests                      # programs on the simulated chip
OSS=/path/to/oss-cad-suite/bin RTL=1 python -m pytest tests   # ... and on the Verilog, comparing state every clock
python -m obverse.agree fw/i2c.obv          # do all roles agree on every path?
make -C test                                # the whole chip through its pins
sby -f formal/proofs.sby                    # the proofs
```

The scripts in `tools/` wrap these for the machine this was developed on.

## Reading on

* [docs/architecture.md](docs/architecture.md): how it works and why it is built this way
* [docs/isa.md](docs/isa.md): the instruction set and assembler
* [docs/programs.md](docs/programs.md): each program's words, limits and parameters
* [docs/verification.md](docs/verification.md): what was checked, how, and what was not
* [docs/info.md](docs/info.md): the data sheet, with a bring-up recipe

## Use of AI

This project was designed and written by an AI, Claude (Anthropic), working in
Claude Code at the request of Dom0Nom: architecture, Verilog, programs,
tools, tests, proofs and this text. The owner set the goal and the limits and
left the engineering decisions to it. Because of that the repository relies on
checks that do not depend on trusting its author: independent wire models
written from the specifications, a second implementation compared in every clock,
formal proofs, and deliberately broken versions that the checks must reject.

The SRAM power step (`librelane_plugin_sram_pdn.py`, `odb_stripes.py`,
`src/pdn_cfg.tcl`) comes from Tiny Tapeout's
[SRAM example](https://github.com/TinyTapeout/ttihp-cmos5l-sram-example), based on
work by Ken Pettit. The SRAM model in `test/sram_model` is IHP's.

Apache 2.0.
