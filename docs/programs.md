# Programs

Words are 16 bits. "Pushes" is what an engine hands to the host. Pins default to
signal 0 on pin 0 and so on. All times derive from `CLK`; every `.param` in a
file can be changed when assembling.

| Program | Words | Host sends | Everyone pushes |
|---|---|---|---|
| `uart` | 14 | bytes | byte; 0xE000 framing error (listeners) |
| `spi` | 44 | A: byte, +0x100 on the last one. B: answers | the byte the other side sent; M: both, controller's first |
| `spi13` | 39 | as `spi` | as `spi` |
| `spifast` | 24 | send count, receive count, words | received words |
| `i2c` | 91 | A: 0x1xx START+address, 0x0xx write, 0x200 read, 0x300 read+NACK, 0x400 STOP. B: bytes to be read | 0x1xx, 0x0xx, 0x400; +0x800 when not acknowledged |
| `can` | 113 | id<<5 \| rtr<<4, dlc<<12, data<<8 ... | 0x8000 \| header, dlc, data, 0x4000 good / 0x4001 bad CRC; 0x5000 sent and acknowledged |
| `usb` | 176 | PID \| flags<<8, then a word or bytes | PID, bytes, 0x4000 good / 0x4001 damaged / 0x4002 no answer |
| `eth10tx` | 25 | number of word pairs, frame in memory | nothing |
| `jtag` | 96 | 2 data scan or 3 instruction scan, bits, data; 5 reset | TDI and TDO per 16 bits, 0x8000 \| ir<<14 \| bits |
| `swd` | 96 | request byte, data low, data high; single zeros for idle | 0x100 \| request, 0x200 \| ack, low, high, 0x300 good / 0x301 bad parity |
| `mdio` | 60 | first 16 frame bits, data for a write | 13 frame bits (+0x8000 nobody answered), data |
| `i2s` | 39 | samples, left first | samples |
| `onewire` | 69 | commands | commands, bytes, 0x100 / 0x101 CRC, 0x200 nobody there |
| `ps2` | 38 | bytes | byte, +0x100 bad parity, +0x200 bad stop bit (listeners) |
| `ws2812` | 17 | G, R, B bytes, +0x100 on the last | bytes (listener) |
| `dmx` | 25 | 0x100 starts a packet, then start code and levels | the same |

`obverse/tools.py` turns SWD and JTAG requests into words and results back.

## What they leave out

* **UART**: 8N1 only. Other formats are small edits to the text.
* **SPI target**: prepares its answers two bytes ahead.
* **I2C**: 7-bit addresses, no multi-controller arbitration (the hardware has it, the program does not use it).
* **CAN**: standard identifiers, no error frames or error counters.
* **USB**: low speed only. The host computes the CRC5 of tokens; data CRC16 is done here. No data toggle tracking.
* **10BASE-T**: transmit only, no collision detection. The pads give logic levels: a transformer and resistors are needed outside.
* **JTAG device**: 4-bit instruction register, IDCODE and BYPASS. Its own TDO words are meaningless to its host.
* **MDIO PHY**: changes data on the falling clock edge.
* **1-Wire**: a master that resets in the middle of a slot is not followed.
* **PS/2**: device to host only.

## Writing a new one: DMX512 in 25 instructions

DMX512 is a 250 kbit/s serial line for stage lights. A packet starts with a break
(at least 92 us low), a mark, and then up to 513 bytes with two stop bits. Read
the specification as a conversation, with the console as A and the lamp as B:

1. *A byte is a start bit, eight data bits, and a stop bit.* A makes the falling
   edge, everybody else waits for it and samples mid-bit from there on:

   ```
   beat tx=a0 t0 @tx mid        ; start bit
   beat tx=ad t0 mid loop.1     ; eight data bits, into everyone's d
   ```

2. *A break is a byte whose stop bit is missing.* So the stop bit is something A
   decides and the others learn. That is what the flag is for:

   ```
   beat tx=af t0 mid            ; 1: a byte. 0: a break has begun
   b.nf break
   ```

   A sets `f` beforehand, from bit 8 of the host's word, in `[a]` instructions.
   After this beat everyone's `f` holds what was on the wire, so everyone takes
   the same branch.

3. *Listeners must accept shorter breaks than consoles send.* Only the time
   differs, so only the duration register does:

   ```
   [a]  set t1, 16 * BIT        ; 104 us in total
   [bm] set t1, 11 * BIT        ; 88 us is enough
   ```

Then check that nobody can lose the thread, for all data and all paths:

```
$ python -m obverse.agree fw/dmx.obv
fw/dmx.obv: all roles agree on every path (43 situations)
```

and test it against a model of the other side (`tests/test_later.py`).
