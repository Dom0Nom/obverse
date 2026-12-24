"""I2S receiver, from the Philips I2S bus specification (1986, rev. 1996):
data and word select are taken on the rising clock edge, most significant bit
first, one clock after word select changes; select 0 is the left channel."""


class Receiver:
    def __init__(self, bclk, ws, sd):
        self.n, self.p, self.bits, self.words, self.last, self.rises = (bclk, ws, sd), 1, None, [], None, []

    def step(self, i, w):
        c, s, d = (w[k] for k in self.n)
        if c and not self.p:
            self.rises.append(i)
            if self.bits is not None:
                self.bits.append(d)
            if self.last is not None and s != self.last:        # this bit was the last of its word
                if self.bits is not None:
                    self.words.append((self.last, len(self.bits), int(''.join(map(str, self.bits)), 2)))
                self.bits = []
            self.last = s
        self.p = c
