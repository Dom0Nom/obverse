## How it works

Obverse is a protocol processor. Its programs describe the conversation on a set
of wires; a role register decides whether an engine plays party A, party B or a
silent monitor. The same program in memory is a controller, a target or a sniffer.

Four engines share a 1024 x 32 bit program memory. Each executes one instruction
every four clocks and has a beat unit that works in every clock: it makes and
awaits edges, samples, shifts, computes CRCs and counts bits for stuffing. Each
engine has two 16-word queues to the host and four signals that can be mapped to
any of the 16 protocol pins.

Programs exist for UART, SPI, I2C, CAN, USB low speed, 10BASE-T (transmit), JTAG,
SWD, MDIO, I2S, 1-Wire, PS/2, WS2812 and DMX512.

The program memory is empty after power-up and is lost when the design is
deselected.

### Host port

SPI mode 0 on HSCK, HMOSI, HMISO and HCS_N, at most clock/12 (5 MHz at 60 MHz). One
command per chip select, most significant bit first.

| Bytes | |
|---|---|
| `01` addr16 word32 ... | write program memory |
| `02` addr16 `00` word32 ... | read it back |
| `03` role<<6\|engine pins16 pc16 | reset an engine, empty its queues, start it |
| `04` mask | stop engines; they let go of their wires |
| `05` 5 bytes back | running<<4 \| fight<<3 \| overrun<<2, then per engine role<<6 \| m<<5 \| x<<4 \| late<<3 \| words waiting (at most 7) |
| `06` engine, free, word16 ... | queue words; the third byte read back says how many fit |
| `07` engine, count, word16 ... | fetch words; the third byte read back says how many there are |

`overrun` means that memory had no spare turn in time, so a word was not written or was
read too late. It takes four engines that never wait for anything. Reading the status
clears it.

RX_READY is high while any engine has words for the host, FAULT while a sticky flag
is set, RUNNING while an engine runs.

## How to test

No external hardware is needed for the first test, because the chip can hold both
ends of a conversation. Clock 60 MHz, or any lower one; all timing scales.

1. Reset. Write `deadbeef` to address 0x3fc and read it back.
2. Load the I2C program to address 0. `python -c "from obverse.asm import *;
   print(*('%08x' % w for w in assemble(open('fw/i2c.obv').read()).words))"`
   prints its words.
3. Connect pull-ups (or enable the RP2040's) on uio[0] and uio[1].
4. Start engine 1 as B (`03 41 3210 0000`), engine 2 as M (`03 82 3210 0000`) and
   engine 0 as A (`03 00 3210 0000`).
5. Queue the target's data to engine 1: `06 01 00 005a 00c3`.
6. Queue the transaction to engine 0: `06 00 00 01a1 0200 0300 0400` (START and
   address 0x50 for reading, read with ACK, read with NACK, STOP).
7. Fetch the words of engines 0, 1 and 2 with `07`. All three say
   `01a1 005a 00c3 0400`. The transaction can be watched on uio[0] (SCL) and
   uio[1] (SDA).

`obverse/host.py` contains these commands as Python functions over any SPI
transfer function; `test/test.py` uses it and shows more examples.

## External hardware

None for the self test. For real use, whatever the protocol needs: pull-ups for I2C
and 1-Wire, a transceiver for CAN, series resistors for USB, a transformer for
Ethernet.
