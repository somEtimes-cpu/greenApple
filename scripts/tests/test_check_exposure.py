import importlib.util
import io
from contextlib import redirect_stdout
from pathlib import Path
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("exposure", ROOT / "check_exposure.py")
exposure = importlib.util.module_from_spec(spec)
spec.loader.exec_module(exposure)
TAILNET = {"100.101.102.103", "fd7a:115c:a1e0::1"}


def publication(
    host="127.0.0.1", port="8080", service="reverse_proxy", target="80/tcp"
):
    return [(service, {target: [{"HostIp": host, "HostPort": port}]})]


class ExposureTests(unittest.TestCase):
    def test_private_fixtures(self):
        for source in ("ss", "lsof"):
            output = (ROOT / "tests/fixtures" / f"{source}-private.txt").read_text()
            sockets = exposure.listeners(output, source)
            self.assertIn(("127.0.0.1", 8080), sockets)
            self.assertEqual(exposure.check(sockets, publication(), TAILNET), [])

    def test_scoped_ipv6_listener_from_ss(self):
        # Tailscale's own listener: ss puts the zone after the closing bracket.
        row = "LISTEN 0 4096 [fd7a:115c:a1e0::1]%tailscale0:53624 [::]:*"
        self.assertEqual(
            exposure.listeners(row, "ss"), {("fd7a:115c:a1e0::1", 53624)}
        )

    def test_ipv4_ipv6_wildcards_and_lan_data_are_rejected(self):
        for source in ("ss", "lsof"):
            for host in (
                "0.0.0.0",
                "[::]",
                "*",
                "192.168.1.2",
                "100.101.102.103",
                "[::ffff:192.168.1.2]",
            ):
                for port in (5432, 6379, 9000, 9001):
                    row = (
                        f"LISTEN 0 128 {host}:{port} *:*"
                        if source == "ss"
                        else f"proc 1 root 1u IPv4 0 0 TCP {host}:{port} (LISTEN)"
                    )
                    self.assertTrue(
                        exposure.check(
                            exposure.listeners(row, source), publication(), TAILNET
                        )
                    )

    def test_proxy_requires_exact_assigned_address(self):
        for host in ("127.0.0.1", *TAILNET):
            self.assertEqual(
                exposure.check({(host, 8080)}, publication(host), TAILNET), []
            )
        for host in ("0.0.0.0", "::", "192.168.1.2", "100.100.100.100"):
            self.assertTrue(exposure.check({(host, 8080)}, publication(host), TAILNET))

    def test_dnat_and_missing_proxy_fail_without_host_socket(self):
        self.assertTrue(exposure.check(set(), [], TAILNET))
        for published in (
            publication("0.0.0.0"),
            publication(port="5432", service="postgres", target="5432/tcp"),
        ):
            self.assertTrue(exposure.check(set(), published, TAILNET))
        self.assertEqual(exposure.check(set(), publication(), TAILNET), [])
        for ports in (None, [], "invalid"):
            with self.assertRaises(ValueError):
                exposure.check(set(), [("reverse_proxy", ports)], TAILNET)

    def test_direct_application_and_public_web_bindings_fail(self):
        for port in (3000, 8000, 80, 443):
            self.assertTrue(exposure.check({("0.0.0.0", port)}, publication(), TAILNET))

    def test_main_prints_only_safe_inventory_and_results(self):
        source = (ROOT / "tests/fixtures/ss-private.txt").read_text()
        outputs = [
            source,
            "100.101.102.103\n",
            "fd7a:115c:a1e0::1\n",
            "123\n",
            'reverse_proxy {"80/tcp":[{"HostIp":"127.0.0.1","HostPort":"8080"}]}',
        ]
        with (
            patch.object(exposure, "run", side_effect=outputs),
            patch.object(exposure.shutil, "which", return_value="ss"),
            patch.object(exposure.sys, "argv", ["check"]),
            redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(exposure.main(), 0)
        self.assertIn("LISTEN [127.0.0.1]:8080", output.getvalue())
        self.assertIn(
            "PASS application containers have no other published ports",
            output.getvalue(),
        )
        self.assertNotIn("docker-proxy", output.getvalue())
        self.assertNotIn("pid=", output.getvalue())

    def test_malformed_inventory_never_passes(self):
        for row in (
            "bad row",
            "LISTEN 0 128 invalid:8080 *:*",
            "LISTEN 0 128 *:99999 *:*",
        ):
            with self.assertRaises((ValueError, IndexError)):
                exposure.listeners(row, "ss")
        with (
            patch.object(exposure, "run", side_effect=OSError),
            patch.object(exposure.sys, "argv", ["check"]),
            redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(exposure.main(), 1)
            self.assertEqual(
                output.getvalue(), "FAIL exposure inventory unavailable or malformed\n"
            )


if __name__ == "__main__":
    unittest.main()
