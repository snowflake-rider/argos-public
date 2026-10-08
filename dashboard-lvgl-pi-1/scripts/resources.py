#!/usr/bin/env python3
"""Read local Pi metrics in a helper process; never run probes on LVGL's thread."""
import argparse
import json
import math
import os
from pathlib import Path
import re
import subprocess
import time


def read(path):
    try:
        return Path(path).read_text().strip()
    except (OSError, UnicodeError):
        return ""


def number(path):
    try:
        return float(read(path))
    except ValueError:
        return None


def command(*args):
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=0.6,
                                env={**os.environ, "LC_ALL": "C"})
        return result.stdout if result.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def cpu_counters(text):
    for line in text.splitlines():
        if line.startswith("cpu "):
            values = [int(v) for v in line.split()[1:9]]
            if len(values) >= 5:
                return sum(values), values[3] + values[4]
    return None


def cpu_percent(previous, current):
    if previous is None or current is None:
        return None
    total, idle = current[0] - previous[0], current[1] - previous[1]
    if total <= 0 or idle < 0 or idle > total:
        return None
    return 100 * (total - idle) / total


def byte_rate(previous, current, elapsed):
    if previous is None or current is None or elapsed <= 0 or current < previous:
        return None
    return (current - previous) / elapsed


def memory(text):
    fields = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1].isdigit():
            fields[parts[0].rstrip(":")] = int(parts[1]) * 1024
    total, available = fields.get("MemTotal"), fields.get("MemAvailable")
    if not total or available is None:
        return None
    return {"total": total, "used": max(0, total - available), "available": available,
            "swap_used": max(0, fields.get("SwapTotal", 0) - fields.get("SwapFree", 0)),
            "swap_total": fields.get("SwapTotal", 0)}


def pmic(text):
    rails, supply = {}, None
    for line in text.splitlines():
        match = re.fullmatch(r"\s*(\w+)_(A|V)\s+(?:current|volt)\(\d+\)=([\d.]+)[AV]\s*", line)
        if match:
            name, kind, value = match.groups()
            value = float(value)
            rails.setdefault(name, {})[kind] = value
            if name == "EXT5V" and kind == "V":
                supply = value
    pairs = [r["A"] * r["V"] for r in rails.values() if "A" in r and "V" in r]
    # A partial response must not masquerade as the complete Pi 5 rail sum.
    power = sum(pairs) if len(pairs) == 12 else None
    return power, supply


def wifi_link(text):
    if "Not connected" in text:
        return {"connected": False}
    if not text.startswith("Connected to "):
        return {}
    result = {"connected": True}
    for key, pattern in {
        "signal": r"signal:\s*(-?[\d.]+)", "rx": r"rx bitrate:\s*([\d.]+)",
        "tx": r"tx bitrate:\s*([\d.]+)", "freq": r"freq:\s*([\d.]+)"
    }.items():
        match = re.search(pattern, text)
        if match:
            result[key] = float(match.group(1))
    match = re.search(r"SSID:\s*([^\n]+)", text)
    if match:
        result["ssid"] = match.group(1)
    return result


def throughput(value):
    if value is None:
        return "Waiting..."
    bits = value * 8
    return f"{bits / 1e6:.2f} Mbps" if bits >= 1e6 else f"{bits / 1e3:.1f} kbps"


def volume(value):
    return f"{value / 2**30:.2f} GiB" if value >= 2**30 else f"{value / 2**20:.1f} MiB"


def card(value="Unavailable", detail="Sensor is not exposed", extra="", level=-1):
    return {"value": value, "detail": detail, "extra": extra, "level": level}


class Sampler:
    def __init__(self, pid):
        self.pid = pid
        self.previous_cpu = None
        self.previous_app = None
        self.previous_time = None
        self.previous_net = {}
        self.peaks = {}
        self.cores = os.cpu_count() or 1
        self.hz = os.sysconf("SC_CLK_TCK")
        self.slow_time = -math.inf
        self.link, self.power, self.supply, self.throttled = {}, None, None, None
        self.wifi = "wlan0"

    def slow_probes(self, now):
        if now - self.slow_time < 2:
            return
        self.slow_time = now
        interfaces = sorted(Path("/sys/class/net").glob("*/wireless"))
        self.wifi = interfaces[0].parent.name if interfaces else "wlan0"
        self.link = wifi_link(command("/usr/sbin/iw", "dev", self.wifi, "link"))
        self.power, self.supply = pmic(command("/usr/bin/vcgencmd", "pmic_read_adc"))
        match = re.search(r"throttled=0x([0-9a-fA-F]+)", command("/usr/bin/vcgencmd", "get_throttled"))
        self.throttled = int(match.group(1), 16) if match else None

    def net(self, interface, elapsed):
        values = [number(f"/sys/class/net/{interface}/statistics/{direction}_bytes") for direction in ("rx", "tx")]
        previous = self.previous_net.get(interface, [None, None])
        rates = [byte_rate(a, b, elapsed) for a, b in zip(previous, values)]
        self.previous_net[interface] = values
        peak = self.peaks.setdefault(interface, [0, 0])
        for i, rate in enumerate(rates):
            if rate is not None:
                peak[i] = max(peak[i], rate)
        return rates, values, peak

    def sample(self):
        self.slow_probes(time.monotonic())
        now = time.monotonic()
        elapsed = now - self.previous_time if self.previous_time is not None else 0
        current_cpu = cpu_counters(read("/proc/stat"))
        cpu = cpu_percent(self.previous_cpu, current_cpu)
        self.previous_cpu = current_cpu
        cards = {}
        clock = number("/sys/devices/system/cpu/cpufreq/policy0/scaling_cur_freq")
        load = read("/proc/loadavg").split()[:3]
        cards["cpu"] = card(f"{cpu:.1f}%" if cpu is not None else "Sampling...",
                            f"{self.cores} cores" + (f" / {clock/1e6:.2f} GHz" if clock is not None else ""),
                            "Load: " + " / ".join(load), cpu if cpu is not None else -1)
        mem = memory(read("/proc/meminfo"))
        cards["ram"] = card()
        if mem:
            used_percent = mem["used"] / mem["total"] * 100
            cards["ram"] = card(volume(mem["used"]), f"of {volume(mem['total'])} / {used_percent:.1f}% used",
                                f"Swap: {mem['swap_used']/2**20:.0f} / {mem['swap_total']/2**20:.0f} MiB", used_percent)
        temp = number("/sys/class/thermal/thermal_zone0/temp")
        fan = None
        for path in Path("/sys/class/hwmon").glob("hwmon*/fan1_input"):
            fan = number(path)
            if fan is not None:
                break
        cards["temp"] = card(f"{temp/1000:.1f} C" if temp is not None else "Unavailable", "CPU internal sensor",
                             f"Fan: {fan:.0f} RPM" if fan is not None else "Fan speed unavailable")
        cards["power"] = card(f"{self.power:.2f} W" if self.power is not None else "Unavailable",
                              "PMIC rail estimate / excludes USB",
                              f"5V input: {self.supply:.3f} V" if self.supply is not None else "Total input watts unavailable")

        rates, totals, peaks = self.net(self.wifi, elapsed)
        for i, key in enumerate(("wifi_rx", "wifi_tx")):
            if totals[i] is None:
                cards[key] = card("Unavailable", f"{self.wifi} is not present")
            elif self.link.get("connected") is False:
                cards[key] = card("Disconnected", self.wifi, "Waiting for Wi-Fi connection")
            else:
                cards[key] = card(throughput(rates[i]), f"Peak observed: {throughput(peaks[i])}",
                                  f"{self.wifi} / total {volume(totals[i])}")
        if self.link.get("connected") is False:
            cards["link"] = card("Disconnected", self.wifi)
            cards["signal"] = card("Disconnected", "No associated access point")
        else:
            rx, tx = self.link.get("rx"), self.link.get("tx")
            top = max(v for v in (rx, tx, 0) if v is not None)
            cards["link"] = card(f"{top:.0f} Mbps" if top else "Unavailable",
                                 f"RX {rx:g} / TX {tx:g} Mbps" if rx and tx else "Link rates not reported",
                                 "Negotiated PHY / not internet max")
            signal = self.link.get("signal")
            frequency = self.link.get("freq")
            cards["signal"] = card(f"{signal:g} dBm" if signal is not None else "Unavailable",
                                   self.link.get("ssid", "SSID unavailable"),
                                   f"{frequency/1000:.3f} GHz / {self.wifi}" if frequency else self.wifi)

        try:
            disk = os.statvfs("/")
            total = disk.f_blocks * disk.f_frsize
            used = (disk.f_blocks - disk.f_bfree) * disk.f_frsize
            cards["disk"] = card(f"{used / total * 100:.1f}%", f"{volume(used)} / {volume(total)} used",
                                 f"Root / {volume(disk.f_bavail * disk.f_frsize)} available", used / total * 100)
        except OSError:
            cards["disk"] = card()

        app = read(f"/proc/{self.pid}/stat").rsplit(")", 1)[-1].split()
        app_percent = None
        if len(app) > 12:
            app_ticks = int(app[11]) + int(app[12])
            delta = byte_rate(self.previous_app, app_ticks, elapsed)
            if delta is not None:
                app_percent = delta / self.hz / self.cores * 100
            self.previous_app = app_ticks
        match = re.search(r"VmRSS:\s+(\d+)", read(f"/proc/{self.pid}/status"))
        rss = int(match.group(1)) / 1024 if match else None
        cards["app"] = card(f"{rss:.1f} MiB" if rss is not None else "Unavailable",
                            f"CPU: {app_percent:.2f}% of device" if app_percent is not None else "CPU: sampling...",
                            "This dashboard process / resident RAM")
        rates, totals, _ = self.net("eth0", elapsed)
        cards["ethernet"] = card(throughput(sum(rates)) if all(r is not None for r in rates) else "Sampling...",
                                 f"In: {throughput(rates[0])}", f"Out: {throughput(rates[1])}")
        if not Path("/sys/class/net/eth0").exists():
            cards["ethernet"] = card("Unavailable", "eth0 is not present")
        elif read("/sys/class/net/eth0/operstate") != "up":
            cards["ethernet"] = card("Disconnected", "eth0 link is down")
        uptime = read("/proc/uptime").split()
        seconds = int(float(uptime[0])) if uptime else 0
        cards["uptime"] = card(f"{seconds//86400}d {seconds//3600%24:02d}h {seconds//60%60:02d}m",
                               "Time since last boot", f"System RAM available: {volume(mem['available'])}" if mem else "")
        flag_names = ((1, "low voltage"), (2, "clock capped"), (4, "throttled"), (8, "temperature limit"))
        if self.throttled is None:
            health = "Power / thermal flags unavailable"
        else:
            current = ", ".join(name for bit, name in flag_names if self.throttled & bit) or "OK"
            past = ", ".join(name for bit, name in flag_names if self.throttled & (bit << 16)) or "none"
            health = f"Power / thermal: {current} | Since boot: {past}"
        self.previous_time = now
        return {"time": now, "cards": cards, "health": health}


def clean(text):
    return str(text).replace("\t", " ").replace("\n", " ").replace("\r", " ")[:150]


def write_frame(path, frame):
    lines = [f"frame\t{frame['time']:.3f}\t{clean(frame['health'])}"]
    for key, value in frame["cards"].items():
        lines.append("\t".join([key, clean(value["value"]), clean(value["detail"]),
                                clean(value["extra"]) or " ", f"{value['level']:.2f}"]))
    temporary = path.with_suffix(".tmp")
    temporary.write_text("\n".join(lines) + "\n")
    temporary.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pid", type=int, default=os.getpid())
    parser.add_argument("--output", type=Path)
    parser.add_argument("--once", action="store_true", help="Print one sampled JSON frame")
    args = parser.parse_args()
    sampler = Sampler(args.pid)
    if args.once:
        sampler.sample()
        time.sleep(1)
        print(json.dumps(sampler.sample(), indent=2))
        return
    if args.output is None:
        parser.error("--output is required unless --once is used")
    while Path(f"/proc/{args.pid}").exists():
        started = time.monotonic()
        try:
            write_frame(args.output, sampler.sample())
        except (OSError, ValueError) as error:
            # The UI marks the previous frame stale, rather than inventing zeros.
            print(f"Resource sample failed: {error}", flush=True)
        time.sleep(max(0.05, 1 - (time.monotonic() - started)))


if __name__ == "__main__":
    main()
