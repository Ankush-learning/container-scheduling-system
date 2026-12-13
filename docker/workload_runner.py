"""Lightweight dynamic CPU/memory load generator for Kubernetes workload pods (Phase 4).

Supports live load changes WITHOUT restarting the pod by watching `/tmp/target_load.json`
(written by the experiment driver via `kubectl exec` to simulate workload drift):
    {"cpu": 0.65, "mem": 256}

Initial load defaults to environment variables `CPU_CORES` and `MEM_MIB`.
Keeps memory resident (pages touched) and runs duty-cycled CPU worker threads so
Kubernetes `metrics-server` (`kubectl top pods`) measures real, changing usage.
"""

from __future__ import annotations

import json
import math
import os
import signal
import sys
import threading
import time
from pathlib import Path

STOP = False
TARGET_LOCK = threading.Lock()
TARGET_CPU = 0.25
TARGET_MEM_MIB = 64
MAX_WORKERS = 2
CONTROL_FILE = Path("/tmp/target_load.json")


def _handle_stop(signum, frame):
    global STOP
    STOP = True


def _cpu_worker(worker_idx: int) -> None:
    """Burn CPU for this worker's share of TARGET_CPU on a 100ms duty cycle."""
    period = 0.1
    x = 1.0001 + worker_idx * 0.1
    while not STOP:
        with TARGET_LOCK:
            cpu = TARGET_CPU
        # Worker 0 handles [0, 1] cores; worker 1 handles (1, 2] cores
        duty = min(1.0, max(0.0, cpu - worker_idx))
        if duty <= 0.005:
            time.sleep(period)
            continue

        t0 = time.perf_counter()
        busy = period * duty
        while (time.perf_counter() - t0) < busy and not STOP:
            x = math.sin(x) * math.cos(x) + 1.0001
        rem = period - (time.perf_counter() - t0)
        if rem > 0.001 and not STOP:
            time.sleep(rem)


def _resize_memory(blocks: list[bytearray], desired_mib: int) -> None:
    """Grow or shrink resident memory blocks to `desired_mib` MiB."""
    desired = max(16, int(desired_mib))
    while len(blocks) < desired:
        blk = bytearray(1024 * 1024)
        for i in range(0, len(blk), 4096):
            blk[i] = 1
        blocks.append(blk)
    while len(blocks) > desired:
        blocks.pop()


def main() -> None:
    global TARGET_CPU, TARGET_MEM_MIB

    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)

    name = os.environ.get("WORKLOAD_NAME", "workload")
    TARGET_CPU = float(os.environ.get("CPU_CORES", "0.25"))
    TARGET_MEM_MIB = int(round(float(os.environ.get("MEM_MIB", "64"))))

    mem_blocks: list[bytearray] = []
    _resize_memory(mem_blocks, TARGET_MEM_MIB)

    threads = []
    for idx in range(MAX_WORKERS):
        t = threading.Thread(target=_cpu_worker, args=(idx,), daemon=True)
        t.start()
        threads.append(t)

    print(
        f"[{name}] started: target_cpu={TARGET_CPU:.2f} cores, target_mem={TARGET_MEM_MIB} MiB",
        flush=True,
    )

    last_mtime = 0.0
    tick = 0
    while not STOP:
        # Check for dynamic load updates without pod restart
        if CONTROL_FILE.exists():
            try:
                mtime = CONTROL_FILE.stat().st_mtime
                if mtime > last_mtime:
                    data = json.loads(CONTROL_FILE.read_text(encoding="utf-8"))
                    new_cpu = float(data.get("cpu", TARGET_CPU))
                    new_mem = int(round(float(data.get("mem", TARGET_MEM_MIB))))
                    with TARGET_LOCK:
                        TARGET_CPU = max(0.02, min(float(MAX_WORKERS), new_cpu))
                        TARGET_MEM_MIB = new_mem
                    _resize_memory(mem_blocks, new_mem)
                    last_mtime = mtime
                    print(
                        f"[{name}] updated load: target_cpu={TARGET_CPU:.2f}, target_mem={TARGET_MEM_MIB} MiB",
                        flush=True,
                    )
            except Exception as exc:
                print(f"[{name}] failed to read control file: {exc}", flush=True)

        if mem_blocks:
            blk = mem_blocks[tick % len(mem_blocks)]
            blk[0] = (blk[0] + 1) % 255
        tick += 1
        time.sleep(0.5)

    print(f"[{name}] exiting cleanly", flush=True)
    sys.exit(0)


if __name__ == "__main__":
    main()
