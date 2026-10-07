#!/usr/bin/env python3
"""Linux/Pi sampling. One process at a time; no service changes or root required."""
import argparse
import csv
import datetime
import json
import os
from pathlib import Path
import statistics
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]
TICKS = os.sysconf('SC_CLK_TCK')
PAGE = os.sysconf('SC_PAGE_SIZE')


def system_cpu():
    values = [int(v) for v in Path('/proc/stat').read_text().splitlines()[0].split()[1:9]]
    return sum(values), values[3] + values[4]


def process_stats(pid):
    try:
        fields = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
        return (int(fields[11]) + int(fields[12]), int(fields[21]) * PAGE / 2**20, int(fields[17]))
    except FileNotFoundError:
        return 0, 0, 0


def temperature():
    try:
        return float(Path('/sys/class/thermal/thermal_zone0/temp').read_text()) / 1000
    except (OSError, ValueError):
        return None


def power_watts():
    # Opt-in to a known sensor: no assumption that the Pi exposes board power.
    path = os.environ.get('ARGOS_POWER_MICROWATTS_PATH')
    if not path:
        return None
    try:
        return float(Path(path).read_text()) / 1e6
    except (OSError, ValueError):
        return None


def sample_phase(name, seconds, output, args=None, allow_early_exit=False):
    proc = None
    log = (output / f'{name}.log').open('w')
    try:
        if args is not None:
            proc = subprocess.Popen([str(ROOT / 'scripts/run.sh'), *args, '--metrics', str(output / f'{name}.jsonl')], stdout=log, stderr=subprocess.STDOUT)
        start = previous = time.monotonic()
        total0, idle0 = system_cpu()
        ticks0 = process_stats(proc.pid)[0] if proc else 0
        rows = []
        with (output / f'{name}.csv').open('w', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=['elapsed_s', 'system_cpu_percent', 'process_cpu_percent', 'rss_mib', 'threads', 'temperature_c', 'power_watts'])
            writer.writeheader()
            while time.monotonic() - start < seconds:
                time.sleep(min(1, max(.001, seconds - (time.monotonic() - start))))
                now = time.monotonic()
                if proc and proc.poll() is not None:
                    if allow_early_exit and proc.returncode == 0:
                        break
                    raise RuntimeError(f'{name} exited unexpectedly ({proc.returncode}); see {name}.log')
                total, idle = system_cpu()
                ticks, rss, threads = process_stats(proc.pid) if proc else (0, 0, 0)
                row = dict(elapsed_s=round(now-start, 3), system_cpu_percent=100 * (1-(idle-idle0)/max(1,total-total0)),
                           process_cpu_percent=100*(ticks-ticks0)/TICKS/(now-previous), rss_mib=rss, threads=threads, temperature_c=temperature(), power_watts=power_watts())
                writer.writerow(row); f.flush(); rows.append(row)
                total0, idle0, ticks0, previous = total, idle, ticks, now
                if len(rows) % 60 == 0:
                    print(f'{name}: {len(rows)}/{seconds}s, CPU {row["process_cpu_percent"]:.1f}% of one core, RSS {rss:.1f} MiB', flush=True)
        return rows
    finally:
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill(); proc.wait()
                raise RuntimeError(f'{name} did not shut down cleanly')
            if proc.returncode != 0:
                raise RuntimeError(f'{name} failed on shutdown ({proc.returncode})')
        log.close()


def summarize(rows):
    result = {}
    for key in ('system_cpu_percent', 'process_cpu_percent', 'rss_mib', 'temperature_c', 'power_watts'):
        values = [r[key] for r in rows if r[key] is not None]
        result[key] = {'mean': statistics.mean(values), 'max': max(values)} if values else None
    result['samples'] = len(rows)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--baseline-seconds', type=int, default=300)
    parser.add_argument('--phase-seconds', type=int, default=600)
    parser.add_argument('--real-video', action='store_true', help='Use ARGOS_VIDEO_URI rather than the synthetic source')
    opts = parser.parse_args()
    if min(opts.baseline_seconds, opts.phase_seconds) < 1:
        parser.error('durations must be positive')
    output = ROOT / 'results' / datetime.datetime.now(datetime.timezone.utc).strftime('benchmark-%Y%m%dT%H%M%SZ')
    output.mkdir(parents=True)
    print(output, flush=True)
    data = {'cpu_convention': 'process 100% = one core; system 100% = all cores', 'cpu_count': os.cpu_count(), 'video_source': 'RTSP' if opts.real_video else 'raw synthetic (no codec decode)', 'phases': {}}
    phases = [('baseline', opts.baseline_seconds, None),
              ('stationary', opts.phase_seconds, ['--demo', '--stationary']),
              ('moving', opts.phase_seconds, ['--demo']),
              ('long-track', opts.phase_seconds, ['--demo', '--history-points', '1000000']),
              ('recording', opts.phase_seconds, ['--demo', '--record']),
              ('camera-transitions', opts.phase_seconds, ['--demo', '--record', '--cycles', '10', '--expect-video']),
              ('video', opts.phase_seconds, ([] if opts.real_video else ['--demo']) + ['--camera', '--expect-video'])]
    data['power_sensor'] = os.environ.get('ARGOS_POWER_MICROWATTS_PATH')
    for name, seconds, args in phases:
        if args is not None:
            args += ['--recordings-dir', str(output / (name + '-tracks'))]
        print(f'Starting {name}: {seconds}s', flush=True)
        data['phases'][name] = summarize(sample_phase(name, seconds, output, args, allow_early_exit=name == "camera-transitions"))
        (output / 'summary.json').write_text(json.dumps(data, indent=2) + '\n')
    print(json.dumps(data, indent=2), flush=True)

if __name__ == '__main__':
    main()
