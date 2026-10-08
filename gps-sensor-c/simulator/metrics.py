"""Linux procfs counters. Disk write_bytes excludes pipe/terminal log traffic."""
import hashlib
import os
from pathlib import Path
import time

TICKS = os.sysconf('SC_CLK_TCK')


def values(path):
    result = {}
    for line in Path(path).read_text().splitlines():
        key, _, value = line.partition(':')
        if value:
            try:
                result[key] = int(value.strip().split()[0])
            except (ValueError, IndexError):
                pass
    return result


class ProcessMeter:
    def __init__(self, pid):
        self.pid = pid
        self.last = None
        self.baseline = None

    def sample(self):
        try:
            root = Path('/proc') / str(self.pid)
            stat = (root / 'stat').read_text().rsplit(')', 1)[1].split()
            cpu = (int(stat[11]) + int(stat[12])) / TICKS
            status = values(root / 'status')
            io = values(root / 'io')
            current = (time.monotonic(), cpu, io.get('write_bytes', 0), io.get('wchar', 0))
            if self.baseline is None:
                self.baseline = current
            elapsed = current[0] - self.last[0] if self.last else 0
            result = {'pid': self.pid, 'cpu_pct': (cpu-self.last[1])/elapsed*100 if elapsed else 0,
                      'rss_bytes': status.get('VmRSS', 0)*1024,
                      'file_rss_bytes': status.get('RssFile', 0)*1024,
                      'write_bytes': io.get('write_bytes', 0),
                      'disk_bps': max(0, current[2]-self.last[2])/elapsed if elapsed else 0,
                      'write_syscalls': io.get('syscw', 0),
                      'write_chars': io.get('wchar', 0),
                      'read_bytes': io.get('read_bytes', 0),
                      'alive': True}
            self.last = current
            return result
        except (OSError, ValueError, IndexError):
            return None


def system_memory():
    try:
        mem = values('/proc/meminfo')
        return {'page_cache_bytes': mem.get('Cached', 0)*1024,
                'available_bytes': mem.get('MemAvailable', 0)*1024,
                'total_bytes': mem.get('MemTotal', 0)*1024,
                'dirty_bytes': mem.get('Dirty', 0)*1024}
    except OSError:
        return {}


def fingerprint(directory):
    result = {}
    for file in sorted(Path(directory).iterdir()):
        if file.is_file():
            digest = hashlib.sha256()
            with file.open('rb') as stream:
                while chunk := stream.read(65536):
                    digest.update(chunk)
            result[file.name] = {'bytes': file.stat().st_size, 'sha256': digest.hexdigest()}
    return result
