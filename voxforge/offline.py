"""No model may download anything by itself (VF-025/VF-026).

Two layers, both on by default in every engine/ASR worker:

1. environment flags that make Hugging Face / Transformers use local files only;
2. a socket guard inside the worker process: any connection that is not loopback fails with
   a clear message. This also covers libraries that ignore the flags (Coqui, torch.hub,
   plain ``requests``).

Only the standard library is used so the guard runs in every engine environment.
"""

from __future__ import annotations

import ipaddress
import socket
from typing import Any

OFFLINE_ENV = {
    "HF_HUB_OFFLINE": "1",
    "TRANSFORMERS_OFFLINE": "1",
    "HF_DATASETS_OFFLINE": "1",
    "HF_HUB_DISABLE_TELEMETRY": "1",
    "VOXFORGE_OFFLINE": "1",
}
_installed = False


class OfflineError(OSError):
    """A library tried to reach the network."""


def is_loopback(host: Any) -> bool:
    if host in (None, "", b"", "localhost", b"localhost"):
        return True
    text = host.decode("ascii", "ignore") if isinstance(host, bytes) else str(host)
    try:
        return ipaddress.ip_address(text.split("%", 1)[0]).is_loopback
    except ValueError:
        return False


def _refuse(host: Any) -> None:
    raise OfflineError(
        f"Ağ erişimi engellendi ({host}). VoxForge model veya ek dosya indirmez; eksik dosyayı Modeller ekranındaki "
        "listeye göre kendiniz yerleştirin."
    )


def install_network_guard() -> None:
    """Block non-loopback connections and name lookups in this process (idempotent)."""
    global _installed
    if _installed:
        return
    _installed = True
    real_connect, real_connect_ex, real_lookup = socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo

    def check(sock: socket.socket, address: Any) -> None:
        if sock.family in (socket.AF_INET, socket.AF_INET6) and not is_loopback(address[0]):
            _refuse(address[0])

    def connect(self: socket.socket, address: Any) -> None:
        check(self, address)
        return real_connect(self, address)

    def connect_ex(self: socket.socket, address: Any) -> int:
        check(self, address)
        return real_connect_ex(self, address)

    def lookup(host: Any, *args: Any, **kwargs: Any) -> Any:
        if not is_loopback(host):
            _refuse(host)
        return real_lookup(host, *args, **kwargs)

    socket.socket.connect = connect  # type: ignore[method-assign]
    socket.socket.connect_ex = connect_ex  # type: ignore[method-assign]
    socket.getaddrinfo = lookup
