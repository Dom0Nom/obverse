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
