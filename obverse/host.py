"""Host side of the chip: byte sequences over any SPI transfer function."""


class Host:
    """xfer(bytes) -> bytes, one chip select. May be a coroutine function."""

    def __init__(self, xfer):
        self.xfer = xfer

    async def load(self, words, base=0):
        await self.xfer(bytes([1, base >> 8, base & 255]) + b''.join(w.to_bytes(4, 'big') for w in words))

    async def read(self, n, base=0):
        r = await self.xfer(bytes([2, base >> 8, base & 255, 0]) + bytes(4 * n))
        return [int.from_bytes(r[4 + 4 * i:8 + 4 * i], 'big') for i in range(n)]

    async def start(self, engine, role, pins=0x3210, pc=0):
        """Starting empties both queues of the engine: send its words afterwards."""
        await self.xfer(bytes([3, role << 6 | engine]) + pins.to_bytes(2, 'big') + pc.to_bytes(2, 'big'))

    async def stop(self, mask=15):
        await self.xfer(bytes([4, mask]))

    async def status(self):
        r = await self.xfer(bytes([5]) + bytes(5))
        eng = [dict(on=r[1] >> 4 + i & 1, role=r[2 + i] >> 6, m=r[2 + i] >> 5 & 1, x=r[2 + i] >> 4 & 1,
                    late=r[2 + i] >> 3 & 1, rx=r[2 + i] & 7) for i in range(4)]
        return dict(fight=r[1] >> 3 & 1, overrun=r[1] >> 2 & 1, engines=eng)

    async def send(self, engine, words):
        """Queues words, waiting for room."""
        words = list(words)
        while words:
            free = (await self.xfer(bytes([6, engine, 0])))[2]
            part, words = words[:free], words[free:]
            if part:
                await self.xfer(bytes([6, engine, 0]) + b''.join(w.to_bytes(2, 'big') for w in part))

    async def take(self, engine):
        n = (await self.xfer(bytes([7, engine, 0])))[2]
        if not n:
            return []
        r = await self.xfer(bytes([7, engine]) + bytes(1 + 2 * n))
        return [int.from_bytes(r[3 + 2 * i:5 + 2 * i], 'big') for i in range(n)]
