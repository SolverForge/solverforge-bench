"""Measure one-way result transfer without a solver or benchmark run."""

import multiprocessing as mp
from multiprocessing.connection import wait
import statistics
import time


def send(pipe, n):
    payload = list(range(n))
    pipe.send((time.monotonic(), payload))
    pipe.close()


if __name__ == "__main__":
    ctx = mp.get_context("spawn")
    for n in (1, 1000, 100000, 500000):
        samples = []
        for _ in range(40):
            rx, tx = ctx.Pipe(False)
            p = ctx.Process(target=send, args=(tx, n))
            p.start()
            tx.close()
            wait([rx, p.sentinel])
            start, data = rx.recv()
            samples.append(time.monotonic() - start)
            p.join()
            assert len(data) == n and p.exitcode == 0
            rx.close()
            p.close()
        print(n, statistics.median(samples), max(samples))
