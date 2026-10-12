"""Host-only checks for misassignment and pending enrollment."""
import copy
import json
from pathlib import Path
import runpy
import unittest

installer = runpy.run_path(str(Path(__file__).with_name("install-device-link.py")))


class DeviceLinksTests(unittest.TestCase):
    def setUp(self):
        self.registry = json.loads(installer["REGISTRY"].read_text())

    def test_duplicate_address_cannot_be_assigned_to_another_pi(self):
        extra = copy.deepcopy(self.registry["links"][1])
        extra.update(pi="pi9999", device_id="pi9999_radar")
        self.registry["links"].append(extra)
        with self.assertRaisesRegex(ValueError, "Duplicate address"):
            installer["validate"](self.registry)

    def test_pending_device_disables_the_radar(self):
        self.registry["links"][0].update(address=None, enrollment="pending-usb-identification")
        links = installer["validate"](self.registry)
        config = installer["drop_in"](links[0])
        self.assertIn("Environment=RADAR_ADDRESS=\n", config)
        self.assertNotIn(self.registry["links"][1]["address"], config)

    def test_registered_address_is_the_only_setting(self):
        link = installer["validate"](self.registry)[1]
        config = installer["drop_in"](link)
        self.assertTrue(config.endswith("[Service]\nEnvironment=RADAR_ADDRESS=" + link["address"] + "\n"))
        self.assertNotIn("ExecStart", config)
        self.assertNotIn("argos-rear-radar", config)

    def test_retired_python_runtime_rejected(self):
        self.registry["links"][0]["receiver_runtime"] = "legacy-python"
        with self.assertRaisesRegex(ValueError, "runtime"):
            installer["validate"](self.registry)

    def test_unknown_runtime_rejected(self):
        self.registry["links"][0]["receiver_runtime"] = "unknown"
        with self.assertRaisesRegex(ValueError, "runtime"):
            installer["validate"](self.registry)

    def test_missing_address_cannot_claim_registration(self):
        self.registry["links"][0].update(address=None, enrollment="registered")
        with self.assertRaisesRegex(ValueError, "Invalid address"):
            installer["validate"](self.registry)


if __name__ == "__main__":
    unittest.main()
