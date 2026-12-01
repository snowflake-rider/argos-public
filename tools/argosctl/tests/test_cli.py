import importlib.machinery
import importlib.util
import json
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import time
import unittest


LAUNCHER = Path(__file__).resolve().parents[1] / "argosctl"
loader = importlib.machinery.SourceFileLoader("argosctl_launcher", str(LAUNCHER))
spec = importlib.util.spec_from_loader(loader.name, loader)
cli = importlib.util.module_from_spec(spec)
loader.exec_module(cli)
CONTRACT = json.loads(cli.CONTRACT.read_text())
NATIVE = cli.WORKSPACE / "devices/pi/cli/build/argosctl"


class HostCLI(unittest.TestCase):
    def args(self, text):
        return cli.parser().parse_intermixed_args(shlex.split(text))

    def test_schema_never_connects(self):
        code, response = cli.execute(self.args("--host pi0805 schema --json"), CONTRACT,
                                     lambda *args: self.fail("schema must be offline"))
        self.assertEqual(code, 0)
        self.assertEqual(response["data"], CONTRACT)

    def test_one_ssh_command_and_matching_envelope(self):
        calls = []
        expected = cli.envelope("status", "pi0805", {"health": "degraded", "partial": False})

        def run(argv, timeout):
            calls.append(argv)
            self.assertEqual(timeout, 20)
            return 0, json.dumps(expected).encode()

        code, value = cli.execute(self.args("--host pi0805 status --json"), CONTRACT, run)
        self.assertEqual(code, 0)
        self.assertEqual(value, expected)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], "ssh")
        self.assertIn("HostName=pi0805.example-tailnet.ts.net", calls[0])
        self.assertIn("StrictHostKeyChecking=yes", calls[0])
        self.assertIn("ProxyCommand=none", calls[0])
        self.assertIn("ClearAllForwardings=yes", calls[0])
        self.assertEqual(shlex.split(calls[0][-1])[2:], ["status", "--json", "--timeout-ms", "10000"])

    def test_remote_shell_quoting(self):
        hostile_path = "/tmp/root with spaces/$(touch should-not-exist)`id`;name"
        forwarded = ["sensors", "latest", "gps", "--root", hostile_path, "--json"]
        argv = cli.ssh_argv("pi0805", "100.64.1.2", forwarded, "/tmp/helper with spaces")
        self.assertEqual(shlex.split(argv[-1]), ["exec", "/tmp/helper with spaces", *forwarded])

    def test_partial_native_failure_is_preserved(self):
        value = cli.envelope("doctor", "pi0805", {"partial": True}, cli.CLIError("CHECK_FAILED", "unavailable", 1))
        code, actual = cli.execute(self.args("--host pi0805 doctor"), CONTRACT,
                                   lambda *_: (1, json.dumps(value).encode()))
        self.assertEqual(code, 1)
        self.assertEqual(actual, value)

    def test_invalid_commands_and_arguments_never_connect(self):
        cases = ["--host pi0805 service restart gps", "--host pi0805 sensors latest vision",
                 "--host pi0805 logs unknown", "--host pi0805 logs gps --since 0s",
                 "--host pi0805 logs gps --since 8d", "--host pi0805 status --limit 20",
                 "--host pi0805 status --since 5m", "status", "--remote-bin /tmp/helper status"]
        for case in cases:
            with self.subTest(case=case), self.assertRaises(cli.CLIError) as error:
                cli.execute(self.args(case), CONTRACT, lambda *_: self.fail("must validate before connecting"))
            self.assertEqual(error.exception.exit_code, 2)

    def test_invalid_hosts_never_run(self):
        for host in ["-oProxyCommand=bad", "pi;id", "pi$(id)", "user@host", "pi\nother"]:
            with self.subTest(host=host), self.assertRaises(cli.CLIError):
                cli.tailnet_destination(host, lambda *_: self.fail("invalid host executed"))

    def test_tailnet_resolution_and_no_lan_fallback(self):
        for host in ('pi0805', 'pi2304'):
            self.assertEqual(cli.tailnet_destination(host, lambda *_: self.fail('pinned host needs no GUI CLI')),
                             host + '.example-tailnet.ts.net')
        peers = {"BackendState": "Running", "Peer": {"id": {
            "HostName": "unconfigured-pi", "DNSName": "unconfigured-pi.example.ts.net.",
            "TailscaleIPs": ["100.77.1.2", "fd7a:115c:a1e0::1234"],
        }}}
        run = lambda *_: (0, json.dumps(peers).encode())
        self.assertEqual(cli.tailnet_destination("unconfigured-pi", run), "100.77.1.2")
        self.assertEqual(cli.tailnet_destination("unconfigured-pi.example.ts.net", run), "100.77.1.2")
        with self.assertRaises(cli.CLIError):
            cli.tailnet_destination("192.168.1.3", run)
        peers["Peer"]["id"]["TailscaleIPs"] = ["192.168.1.3"]
        with self.assertRaises(cli.CLIError):
            cli.tailnet_destination("unconfigured-pi", run)
        peers["BackendState"] = "Stopped"
        with self.assertRaises(cli.CLIError):
            cli.tailnet_destination("unconfigured-pi", run)

    def test_response_validation(self):
        cases = [(255, b"private stderr must not leak", "SSH_FAILED"),
                 (127, b"", "HELPER_UNAVAILABLE"), (0, b"a login banner", "INVALID_RESPONSE"),
                 (0, b'{"schema_version":2}', "INVALID_RESPONSE"),
                 (0, b'NaN', "INVALID_RESPONSE")]
        for code, raw, expected in cases:
            with self.subTest(code=code, raw=raw), self.assertRaises(cli.CLIError) as error:
                cli.execute(self.args("--host pi0805 status"), CONTRACT, lambda *_: (code, raw))
            self.assertEqual(error.exception.code, expected)
        response = cli.envelope("status", "pi0805", {})
        with self.assertRaises(cli.CLIError):
            cli.validate_response(response, "doctor", 0)
        with self.assertRaises(cli.CLIError):
            cli.validate_response(response, "status", 1)

    def test_actual_transport_bounds(self):
        code, raw = cli.run_bounded([sys.executable, "-c", "print('ok')"], 2)
        self.assertEqual((code, raw), (0, b"ok\n"))
        start = time.monotonic()
        with self.assertRaises(cli.CLIError) as error:
            cli.run_bounded([sys.executable, "-c", "import time; time.sleep(10)"], 0.1)
        self.assertEqual(error.exception.code, "TIMEOUT")
        self.assertLess(time.monotonic() - start, 2)
        with self.assertRaises(cli.CLIError) as error:
            cli.run_bounded([sys.executable, "-c", "print('x'*10000)"], 2, 100)
        self.assertEqual(error.exception.code, "OUTPUT_LIMIT")

    def test_launcher_usage_errors_are_json(self):
        for args in [["status", "--bad"], ["logs", "gps", "--limit", "-1"],
                     ["--host", "pi0805", "logs", "osrm"],
                     ["--host", "pi0805", "status", "--root", "relative"]]:
            result = subprocess.run([sys.executable, str(LAUNCHER), *args], capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertFalse(result.stderr)
            self.assertEqual(json.loads(result.stdout)["errors"][0]["code"], "INVALID_ARGUMENT")

    @unittest.skipUnless(NATIVE.exists(), "build native helper first")
    def test_native_and_host_schema_match(self):
        native = subprocess.run([str(NATIVE), "schema", "--json"], check=True, capture_output=True)
        host = subprocess.run([str(LAUNCHER), "schema", "--json"], check=True, capture_output=True)
        self.assertEqual(json.loads(native.stdout)["data"], json.loads(host.stdout)["data"])

    @unittest.skipUnless(NATIVE.exists(), "build native helper first")
    def test_native_argument_errors_and_missing_database(self):
        for args in [["service", "restart", "gps"], ["status", "--since", "5m"],
                     ["logs", "radar", "--limit", "0"], ["logs", "radar", "--since", "1m;id"],
                     ["sensors", "latest", "vision"], ["logs", "osrm"],
                     ["--root", "relative", "status"]]:
            result = subprocess.run([str(NATIVE), *args], capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertFalse(result.stderr)
            self.assertEqual(json.loads(result.stdout)["errors"][0]["code"], "INVALID_ARGUMENT")
        with tempfile.TemporaryDirectory() as root:
            result = subprocess.run([str(LAUNCHER), "--local-bin", str(NATIVE), "--root", root,
                                     "sensors", "latest", "gps", "--json"], capture_output=True)
            self.assertEqual(result.returncode, 1)
            value = json.loads(result.stdout)
            self.assertEqual(value["data"]["state"], "unavailable")
            self.assertFalse(list(Path(root).iterdir()))


if __name__ == "__main__":
    unittest.main()
