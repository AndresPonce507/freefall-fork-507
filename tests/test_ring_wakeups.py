import asyncio
import threading

from freefall.capture.ring import FrameRing
from freefall.types import Frame


def test_wait_ends_with_the_frame_that_satisfies_it_and_looks_only_when_woken():
    async def go():
        ring = FrameRing()
        looks = []

        def wants(frame):
            looks.append(frame.seq)
            return frame.t > 1.0

        # The capture thread pushes: one frame that does not satisfy, then one that does.
        threading.Timer(0.05, lambda: ring.push(Frame(b"", 1, 1, 0.5))).start()
        threading.Timer(0.10, lambda: ring.push(Frame(b"", 1, 1, 2.0))).start()
        got = await ring.wait_for(wants, timeout=2.0)
        assert got is not None and got.seq == 2
        assert looks == [1, 1, 2]  # one look per push; a 15 ms poll would look about 6 times

    asyncio.run(go())


def test_wait_ends_at_its_deadline_without_a_frame():
    async def go():
        ring = FrameRing()
        ring.push(Frame(b"", 1, 1, 1.0))
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        assert await ring.wait_for(lambda f: f.t > 5.0, timeout=0.1) is None
        assert 0.09 <= loop.time() - t0 < 0.3
        assert ring._waiters == []

    asyncio.run(go())
