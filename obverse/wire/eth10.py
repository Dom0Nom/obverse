"""10BASE-T receiver side (IEEE 802.3 clauses 7 and 14) working on the two
driven levels in every clock: Manchester with 50 ns halves, a one rising in
the middle of the bit; the line is differential, idle is no voltage."""
import zlib
from ..clock import CLOCK_HZ

HALF = CLOCK_HZ // 20_000_000


def packet(frame):
    """Preamble, delimiter, padded frame and FCS as bits in wire order."""
    frame = bytes(frame).ljust(60, b'\0')
    raw = b'\x55' * 7 + b'\xd5' + frame + zlib.crc32(frame).to_bytes(4, 'little')
    return [b >> i & 1 for b in raw for i in range(8)]


class Receiver:
    def __init__(self, tp, tn):
        self.pins, self.wave = (tp, tn), []

    def step(self, cycle, nets):
        self.wave.append((nets[self.pins[0]], nets[self.pins[1]]))
        return {}

    def decode(self):
        """Returns (frames, link pulse lengths, errors)."""
        frames, pulses, errors, i, w = [], [], [], 0, self.wave
        while i < len(w):
            if w[i][0] == w[i][1]:
                if w[i] == (1, 1):
                    errors.append((i, 'both high'))
                i += 1
                continue
            j = i
            while j < len(w) and w[j][0] != w[j][1]:
                j += 1
            burst = [a for a, _ in w[i:j]]
            if len(burst) <= 4 * HALF:
                pulses.append((len(burst), burst[0]))
            else:
                frames.append(self.frame(burst, i, errors))
            i = j
        return frames, pulses, errors

    def frame(self, burst, at, errors):
        # the preamble begins with a one: its first half is low
        bits, k = [], 0
        while k + 2 * HALF <= len(burst):
            a, b = burst[k:k + HALF], burst[k + HALF:k + 2 * HALF]
            if len(set(a)) > 1 or len(set(b)) > 1:
                errors.append((at + k, 'edge out of place'))
            if a[0] == b[0]:
                break                                   # no edge in the middle: end of frame
            bits.append(b[0])
            k += 2 * HALF
        tail = burst[k:]
        if set(tail) != {1} or len(tail) < 5 * HALF:    # at least 250 ns high
            errors.append((at + k, 'end of frame', len(tail)))
        raw = bytes(sum(b << i for i, b in enumerate(bits[k:k + 8])) for k in range(0, len(bits), 8))
        start = raw.find(b'\xd5')
        body = raw[start + 1:]
        if len(bits) % 8 or set(raw[:start]) != {0x55} or start < 7 or \
                zlib.crc32(body[:-4]).to_bytes(4, 'little') != body[-4:]:
            errors.append((at, 'bad frame'))
        return body[:-4]
