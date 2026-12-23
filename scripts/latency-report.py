#!/usr/bin/env python3
"""Summarise WayTouch host latency telemetry from a host log.

The Rust host prints one `TOUCH_STATS ...` line every 5 seconds with:
  * evdev→ACK (p50/p95/p99)
  * per-stage p50/p95/p99/max in ms:
      capture   = kernel evdev timestamp → input handler entry
      mapping   = handler entry → frame enqueued for the TCP worker
      queue     = enqueue → worker starts writing (queueing/coalescing wait)
      transport = write start → touch ACK received (TCP + Android service read,
                  validation, MotionEvent creation, InputManager inject, ACK)
      total     = kernel timestamp → ACK received
  * dropped/coalesced frame counters

Timing methodology and clock-domain caveats are documented in docs/LATENCY.md.
This script only aggregates what the host actually logged; it cannot replace a
real device run.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

NUMBER = r"([0-9]+(?:\.[0-9]+)?)"
BASE = re.compile(
    r"TOUCH_STATS count=(\d+) input_coalesced=(\d+) input_dropped=(\d+) "
    r"tcp_coalesced=(\d+) tcp_dropped=(\d+) "
    r"evdev_ack_p50_ms=" + NUMBER + r" evdev_ack_p95_ms=" + NUMBER + r" evdev_ack_p99_ms=" + NUMBER
)
STAGE = re.compile(
    r"stage_capture_p50_ms=" + NUMBER + r" stage_capture_p95_ms=" + NUMBER +
    r" stage_capture_p99_ms=" + NUMBER + r" stage_capture_max_ms=" + NUMBER +
    r" stage_mapping_p50_ms=" + NUMBER + r" stage_mapping_p95_ms=" + NUMBER +
    r" stage_mapping_p99_ms=" + NUMBER + r" stage_mapping_max_ms=" + NUMBER +
    r" stage_queue_p50_ms=" + NUMBER + r" stage_queue_p95_ms=" + NUMBER +
    r" stage_queue_p99_ms=" + NUMBER + r" stage_queue_max_ms=" + NUMBER +
    r" stage_transport_p50_ms=" + NUMBER + r" stage_transport_p95_ms=" + NUMBER +
    r" stage_transport_p99_ms=" + NUMBER + r" stage_transport_max_ms=" + NUMBER +
    r" stage_total_p50_ms=" + NUMBER + r" stage_total_p95_ms=" + NUMBER +
    r" stage_total_p99_ms=" + NUMBER + r" stage_total_max_ms=" + NUMBER
)
STAGES = ("capture", "mapping", "queue", "transport", "total")
SCENARIO = re.compile(r"^#\s*scenario\s*:\s*(.+)$", re.IGNORECASE)


def parse_log(text: str) -> list[dict]:
    scenarios: list[dict] = []
    current = {"scenario": "default", "windows": []}
    for line in text.splitlines():
        marker = SCENARIO.match(line.strip())
        if marker:
            if current["windows"]:
                scenarios.append(current)
            current = {"scenario": marker.group(1).strip(), "windows": []}
            continue
        match = BASE.search(line)
        if not match:
            continue
        window: dict = {
            "count": int(match.group(1)),
            "input_coalesced": int(match.group(2)),
            "input_dropped": int(match.group(3)),
            "tcp_coalesced": int(match.group(4)),
            "tcp_dropped": int(match.group(5)),
            "ack_p50_ms": float(match.group(6)),
            "ack_p95_ms": float(match.group(7)),
            "ack_p99_ms": float(match.group(8)),
            "stages": {},
        }
        stage = STAGE.search(line)
        if stage:
            values = [float(group) for group in stage.groups()]
            for index, name in enumerate(STAGES):
                window["stages"][name] = {
                    "p50_ms": values[index * 4],
                    "p95_ms": values[index * 4 + 1],
                    "p99_ms": values[index * 4 + 2],
                    "max_ms": values[index * 4 + 3],
                }
        current["windows"].append(window)
    if current["windows"]:
        scenarios.append(current)
    return scenarios


def summarize(text: str) -> dict:
    scenarios = parse_log(text)
    rows = []
    for scenario in scenarios:
        windows = scenario["windows"]
        if not windows:
            continue
        last = windows[-1]
        row = {
            "scenario": scenario["scenario"],
            "windows": len(windows),
            "frames": sum(item["count"] for item in windows),
            "input_dropped": sum(item["input_dropped"] for item in windows),
            "tcp_dropped": sum(item["tcp_dropped"] for item in windows),
            "ack_p50_ms": max(item["ack_p50_ms"] for item in windows),
            "ack_p95_ms": max(item["ack_p95_ms"] for item in windows),
            "ack_p99_ms": max(item["ack_p99_ms"] for item in windows),
            "stages": {},
        }
        if last["stages"]:
            for name in STAGES:
                row["stages"][name] = {
                    key: max(item["stages"][name][key] for item in windows if name in item["stages"])
                    for key in ("p50_ms", "p95_ms", "p99_ms", "max_ms")
                }
        rows.append(row)
    return {"source": "waytouch-host TOUCH_STATS telemetry", "scenarios": rows}


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    log = Path(sys.argv[1]).expanduser()
    json_out = None
    if len(sys.argv) >= 4 and sys.argv[2] == "--json":
        json_out = Path(sys.argv[3])
    text = log.read_text(encoding="utf-8", errors="replace")
    report = summarize(text)
    if json_out is not None:
        json_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if not report["scenarios"]:
        print("No TOUCH_STATS lines found. Was this a host controller log with an active Android connection?")
        return 1
    for row in report["scenarios"]:
        print(f"\nScenario: {row['scenario']}  (windows={row['windows']}, frames={row['frames']})")
        print(f"  evdev→ACK  p50 {row['ack_p50_ms']:.2f}  p95 {row['ack_p95_ms']:.2f}  p99 {row['ack_p99_ms']:.2f} ms")
        print(f"  dropped    input {row['input_dropped']}  tcp {row['tcp_dropped']}")
        if row["stages"]:
            print("  stages (p50 / p95 / p99 / max ms):")
            for name in STAGES:
                stage = row["stages"][name]
                print(
                    f"    {name:<10} {stage['p50_ms']:6.2f} / {stage['p95_ms']:6.2f} / "
                    f"{stage['p99_ms']:6.2f} / {stage['max_ms']:6.2f}"
                )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
