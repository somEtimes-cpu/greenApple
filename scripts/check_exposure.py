"""Check host TCP listeners and greenApple Docker publications without printing processes."""

import ipaddress
import json
import shutil
import subprocess
import sys

PROXY_PORT = 8080
INTERNAL_PORTS = {3000, 8000, 5432, 6379, 9000, 9001}
DATA_PORTS = {5432, 6379, 9000, 9001}


def endpoint(value):
    host, port = value.rsplit(":", 1)
    # ss prints scoped IPv6 as [addr]%iface (the zone sits outside the brackets).
    host = host.split("%", 1)[0].strip("[]")
    if not port.isdecimal() or not 0 < int(port) < 65536:
        raise ValueError("invalid port")
    if host != "*":
        ipaddress.ip_address(host)
    return host, int(port)


def listeners(output, source):
    result = set()
    for line in output.splitlines():
        fields = line.split()
        if not fields or fields[0] in {"State", "Netid", "COMMAND"}:
            continue
        if source == "ss":
            # ss -ltnp; some versions include the Netid column.
            index = fields.index("LISTEN")
            result.add(endpoint(fields[index + 3]))
        else:
            if fields[-1] != "(LISTEN)":
                raise ValueError("invalid lsof row")
            result.add(endpoint(fields[-2]))
    return result


def loopback(host):
    if host == "*":
        return False
    address = ipaddress.ip_address(host.split("%", 1)[0])
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    return address.is_loopback


def check(sockets, publications, tailnet):
    """Only the proxy may be published; data loopback listeners remain private."""
    failures = []
    for host, port in sorted(sockets):
        if port == PROXY_PORT and host != "127.0.0.1" and host not in tailnet:
            failures.append("proxy binding")
        if port in DATA_PORTS and not loopback(host):
            failures.append(f"private port {port}")
        if port in INTERNAL_PORTS - DATA_PORTS:
            failures.append(f"unpublished application port {port}")
        if port in {80, 443} and host not in tailnet:
            failures.append(f"web binding {port}")
    proxy = False
    for service, ports in publications:
        if not isinstance(ports, dict):
            raise ValueError("invalid Docker ports")
        for container_port, bindings in ports.items():
            for binding in bindings or []:
                host = binding["HostIp"]
                port = int(binding["HostPort"])
                if (
                    service != "reverse_proxy"
                    or container_port != "80/tcp"
                    or port != PROXY_PORT
                    or (host != "127.0.0.1" and host not in tailnet)
                ):
                    failures.append("Docker publication")
                else:
                    proxy = True
    if not proxy:
        failures.append("proxy publication missing")
    return sorted(set(failures))


def run(args):
    return subprocess.run(
        args, check=True, capture_output=True, text=True, timeout=15
    ).stdout


def main():
    try:
        if len(sys.argv) != 1:
            raise ValueError("no arguments supported")
        source = "ss" if shutil.which("ss") else "lsof"
        sockets = listeners(
            run(
                ["ss", "-ltnp"]
                if source == "ss"
                else ["lsof", "-nP", "-iTCP", "-sTCP:LISTEN"]
            ),
            source,
        )
        # Verify exact assigned addresses, not the entire CGNAT range.
        tailnet = set()
        for flag in ("-4", "-6"):
            for address in run(["tailscale", "ip", flag]).splitlines():
                tailnet.add(str(ipaddress.ip_address(address)))
        ids = run(
            [
                "docker",
                "ps",
                "-q",
                "--filter",
                "label=com.docker.compose.project=greenapple-prod",
            ]
        ).split()
        publications = []
        for container in ids:
            # Never inspect/print environment variables or container commands.
            record = run(
                [
                    "docker",
                    "inspect",
                    "--format",
                    '{{index .Config.Labels "com.docker.compose.service"}} {{json .NetworkSettings.Ports}}',
                    container,
                ]
            )
            service, ports = record.split(" ", 1)
            publications.append((service, json.loads(ports)))
        for host, port in sorted(sockets):
            print(f"LISTEN [{host}]:{port}")
        failures = check(sockets, publications, tailnet)
    except (
        OSError,
        ValueError,
        IndexError,
        KeyError,
        TypeError,
        subprocess.SubprocessError,
    ):
        print("FAIL exposure inventory unavailable or malformed")
        return 1
    for name in failures:
        print(f"FAIL {name}")
    if failures:
        return 1
    print("PASS proxy publication on loopback or assigned Tailscale address only")
    print("PASS application containers have no other published ports")
    print("PASS 5432/6379/9000/9001 have no non-loopback TCP listeners")
    return 0


if __name__ == "__main__":
    sys.exit(main())
