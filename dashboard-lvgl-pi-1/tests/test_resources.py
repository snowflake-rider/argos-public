import importlib.util
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("resources", Path(__file__).resolve().parents[1] / "scripts/resources.py")
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)


class ResourceCalculations(unittest.TestCase):
    def test_cpu_excludes_duplicate_guest_counters_and_counts_iowait_as_idle(self):
        before = r.cpu_counters("cpu 100 0 20 800 30 0 0 0 10 0\ncpu0 10 0 0 0\n")
        after = r.cpu_counters("cpu 140 0 30 830 50 0 0 0 20 0\n")
        self.assertEqual(before, (950, 830))
        self.assertEqual(r.cpu_percent(before, after), 50)

    def test_first_sample_reset_and_zero_interval_are_unknown(self):
        self.assertIsNone(r.cpu_percent(None, (100, 80)))
        self.assertIsNone(r.cpu_percent((100, 80), (100, 80)))
        self.assertIsNone(r.byte_rate(500, 20, 1))
        self.assertIsNone(r.byte_rate(500, 700, 0))
        self.assertIsNone(r.byte_rate(None, 700, 1))
        self.assertEqual(r.byte_rate(1000, 251000, 2), 125000)
        self.assertEqual(r.throughput(125000), "1.00 Mbps")

    def test_ram_uses_available_memory_not_only_free_memory(self):
        result = r.memory("MemTotal: 8000000 kB\nMemFree: 100000 kB\nMemAvailable: 5000000 kB\nSwapTotal: 2048000 kB\nSwapFree: 2047000 kB\n")
        self.assertEqual(result["used"], 3000000 * 1024)
        self.assertEqual(result["swap_used"], 1000 * 1024)
        self.assertIsNone(r.memory("MemTotal: 8000000 kB\n"))

    def test_power_pairs_matching_rails_excludes_input_voltage_only(self):
        currents = [f"RAIL_{i}_A current({i})=0.500000A" for i in range(12)]
        volts = [f"RAIL_{i}_V volt({i+12})=2.000000V" for i in reversed(range(12))]
        power, supply = r.pmic("\n".join(currents + volts + ["EXT5V_V volt(24)=5.050000V"]))
        self.assertEqual(power, 12)
        self.assertEqual(supply, 5.05)
        self.assertEqual(r.pmic("EXT5V_V volt(24)=5.050000V"), (None, 5.05))
        self.assertIsNone(r.pmic("\n".join(currents[:-1] + volts))[0])

    def test_wifi_bitrates_signal_and_disconnection(self):
        sample = "Connected to aa:bb:cc:dd:ee:ff (on wlan0)\n\tSSID: Sample WiFi\n\tfreq: 5180.0\n\tsignal: -50 dBm\n\trx bitrate: 390.0 MBit/s VHT-MCS 8\n\ttx bitrate: 351.0 MBit/s\n"
        result = r.wifi_link(sample)
        self.assertEqual((result["rx"], result["tx"], result["signal"]), (390, 351, -50))
        self.assertEqual(result["ssid"], "Sample WiFi")
        self.assertEqual(r.wifi_link("Not connected.\n"), {"connected": False})
        self.assertEqual(r.wifi_link(""), {})

    def test_slow_or_missing_sensor_command_does_not_hang_sampler(self):
        with patch.object(r.subprocess, "run", side_effect=subprocess.TimeoutExpired("iw", .6)):
            self.assertEqual(r.command("iw"), "")
        with patch.object(r.subprocess, "run", side_effect=FileNotFoundError):
            self.assertEqual(r.command("vcgencmd"), "")
        self.assertEqual(r.clean("SSID\twith\nseparators"), "SSID with separators")


if __name__ == "__main__":
    unittest.main()
