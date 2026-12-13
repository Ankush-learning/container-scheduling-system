"""Lightweight dynamic CPU/memory load generator for Kubernetes workload pods (Phase 4).

Reads environment variables:
  - CPU_CORES: target CPU busy fraction (e.g., 0.50 = 50% of 1 core, 1.2 = 1.2 cores)
  - MEM_MIB: target resident memory footprint to allocate and touch (MiB)
  - WORKLOAD_NAME: label for logging

Keeps memory allocated and runs a duty-cycled CPU burn loop so Kubernetes
metrics-server (`kubectl top pods`) measures real, controllable CPU and memory usage.
"""

from __future__ import annotations

import math
import os
import signal
import sys
import threading
import time

STOP = False


def _handle_stop(signum, frame):
    global STOP
    STOP = True


def _cpu_worker(duty: float) -> None:
    """Burn CPU for `duty` fraction (0..1) of each 100ms period."""
    period = 0.1
    x = 1.0001
    while not STOP:
        t0 = time.perf_counter()
        busy = period * min(1.0, max(0.0, duty))
        while (time.perf_counter() - t0) < busy and not STOP:
            x = math.sin(x) * math.cos(x) + 1.0001
        rem = period - (time.perf_counter() - t0)
        if rem > 0.001 and not STOP:
            time.sleep(rem)


def main() -> None:
    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)

    name = os.environ.get("WORKLOAD_NAME", "workload")
    cpu_cores = float(os.environ.get("CPU_CORES", "0.25"))
    mem_mib = float(os.environ.get("MEM_MIB", "64"))

    # Allocate resident memory in 1 MiB chunks and touch pages so RSS matches MEM_MIB
    num_chunks = max(1, int(round(mem_mib)))
    mem_blocks = [bytearray(1024 * 1024) for _ in range(num_chunks)]
    for blk in mem_blocks:
        for i in range(0, len(blk), 4096):
            blk[i] = 1

    # Spawn enough threads to hit `cpu_cores` duty cycle
    full_threads = int(cpu_cores)
    rem_duty = cpu_cores - full_threads
    threads = []
    for _ in range(full_threads):
        t = threading.Thread(target=_cpu_worker, args=(1.0,), daemon=True)
        t.start()
        threads.append(t)
    if rem_duty > 0.01:
        t = threading.Thread(target=_cpu_worker, args=(rem_duty,), daemon=True)
        t.start()
        threads.append(t)

    print(
        f"[{name}] started: target_cpu={cpu_cores:.2f} cores, target_mem={num_chunks} MiB",
        flush=True,
    )

    # Periodically touch a few pages so memory remains resident and active
    idx = 0
    while not STOP:
        blk = mem_blocks[idx % len(mem_blocks)]
        blk[0] = (blk[0] + 1) % 255
        idx += 1
        time.sleep(1.0)

    print(f"[{name}] exiting cleanly", flush=True)
    sys.exit(0)


if __name__ == "__main__":
    main()
