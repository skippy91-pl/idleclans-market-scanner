"""Resolve a safe Tailscale interface address before launching HELM."""

from __future__ import annotations

import ipaddress
import os
import subprocess
from pathlib import Path
from typing import Any

import uvicorn

TAILSCALE_IPV4 = ipaddress.ip_network("100.64.0.0/10")
TAILSCALE_IPV6 = ipaddress.ip_network("fd7a:115c:a1e0::/48")


def _is_tailnet_ip(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    network = TAILSCALE_IPV4 if address.version == 4 else TAILSCALE_IPV6
    return address in network


def resolve_bind_host(
    env: dict[str, str] | None = None,
    *,
    interface_path: Path = Path("/sys/class/net/tailscale0"),
    runner: Any = subprocess.run,
) -> str:
    """Use the tailscale0 address, or a validated explicit Tailscale IP override.

    Wildcards, public addresses, hostnames, and loopback addresses are rejected.
    """
    values = os.environ if env is None else env
    override = str(values.get("HELM_BIND_HOST", "")).strip()
    if override:
        if not _is_tailnet_ip(override):
            raise RuntimeError(
                "HELM_BIND_HOST must be an IPv4 100.64.0.0/10 or "
                "Tailscale IPv6 fd7a:115c:a1e0::/48 address."
            )
        return override

    if not interface_path.exists():
        raise RuntimeError(
            "tailscale0 is unavailable. Start Tailscale or set HELM_BIND_HOST "
            "to this server's Tailscale IP; HELM will not bind to a public or wildcard address."
        )
    try:
        completed = runner(
            ["tailscale", "ip", "-4"],
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(
            "Could not resolve the tailscale0 IPv4 address; start Tailscale "
            "or set a validated HELM_BIND_HOST."
        ) from exc
    addresses = [
        line.strip()
        for line in completed.stdout.splitlines()
        if _is_tailnet_ip(line.strip())
    ]
    if not addresses:
        raise RuntimeError(
            "tailscale ip -4 returned no valid Tailscale IPv4 address; refusing to start."
        )
    return addresses[0]


def main() -> None:
    host = resolve_bind_host()
    raw_port = os.getenv("HELM_PORT", "8080")
    try:
        port = int(raw_port)
    except ValueError as exc:
        raise SystemExit("HELM_PORT must be an integer between 1 and 65535.") from exc
    if not 1 <= port <= 65535:
        raise SystemExit("HELM_PORT must be an integer between 1 and 65535.")
    uvicorn.run(
        "tools.helm_dashboard:app",
        host=host,
        port=port,
        workers=1,
        access_log=False,
        proxy_headers=False,
        server_header=False,
    )


if __name__ == "__main__":
    main()
