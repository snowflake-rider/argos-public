#!/usr/bin/env python3
"""Summarize an existing benchmark without rerunning the workload."""
import csv
import json
from pathlib import Path
import statistics
import sys

path = Path(sys.argv[1])
summary = json.loads((path/'summary.json').read_text())
print('| Phase | Process CPU mean (one core) | System CPU mean (all cores) | RSS mean / max MiB | Temperature max °C |')
print('|---|---:|---:|---:|---:|')
for name, p in summary['phases'].items():
    print(f'| {name} | {p["process_cpu_percent"]["mean"]:.2f}% | {p["system_cpu_percent"]["mean"]:.2f}% | {p["rss_mib"]["mean"]:.1f} / {p["rss_mib"]["max"]:.1f} | {p["temperature_c"]["max"]:.1f} |')
    metrics = path/f'{name}.jsonl'
    if not metrics.exists():
        continue
    rows = [json.loads(line) for line in metrics.read_text().splitlines()]
    valid = [r for r in rows if r['present_count'] > 0]
    print(f'<!-- {name}: renderer={rows[-1]["renderer"]}; median per-second render CPU p95={statistics.median(r["render_cpu_p95_ms"] for r in valid):.3f} ms; max GUI timer lateness={max(r["event_loop_max_delay_ms"] for r in rows):.1f} ms; final sink rendered/dropped={rows[-1]["video_rendered"]}/{rows[-1]["video_dropped"]} -->')
