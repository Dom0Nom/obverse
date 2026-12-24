"""Host-side helpers that turn requests into the words the programs expect."""


def swd_bits(bits):
    """Any bit sequence as words for swd.obv: single zeros, and eights that start with a 1.
    A group that happens to be a valid request would be answered, so it is refused."""
    bits, out = list(bits), []
    while bits:
        if not bits[0]:
            out.append(0)
            bits = bits[1:]
            continue
        b, bits = (bits[:8] + [0] * 8)[:8], bits[8:]
        if not b[6] and b[7] and not sum(b) & 1:
            raise ValueError('these bits form a request')
        out.append(sum(v << i for i, v in enumerate(b)))
    return out


SWD_START = swd_bits([1] * 56 + [0xE79E >> i & 1 for i in range(16)] + [1] * 56 + [0] * 4)


def swd_request(ap, read, addr):
    v = ap << 1 | read << 2 | (addr >> 2 & 3) << 3
    return 0x81 | v | (bin(v).count('1') & 1) << 5


def swd_read(ap, addr):
    return [swd_request(ap, 1, addr)]


def swd_write(ap, addr, value):
    return [swd_request(ap, 0, addr), value & 0xffff, value >> 16]


def jtag_scan(ir, value, bits):
    """Always one data word more than full words, because the probe fetches ahead."""
    return [3 if ir else 2, bits] + [value >> k & 0xffff for k in range(0, bits + (bits % 16 == 0) * 16, 16)]


def jtag_results(words):
    """(instruction scan?, bits, tdi, tdo) for each scan in what an engine pushed."""
    out, part = [], []
    words = list(words)
    while words:
        # data words come in pairs; the count word ends a scan
        if len(part) % 2 == 0 and words[0] & 0x8000 and len(part) // 2 == ((words[0] & 0x3fff) + 15) // 16:
            n, ir = words[0] & 0x3fff, words[0] >> 14 & 1
            vals = []
            for s in (0, 1):
                v = 0
                for k, w in enumerate(part[s::2]):
                    left = min(16, n - 16 * k)
                    v |= (w >> 16 - left) << 16 * k
                vals.append(v)
            out.append((ir, n, *vals))
            part = []
        else:
            part.append(words[0])
        words = words[1:]
    return out
