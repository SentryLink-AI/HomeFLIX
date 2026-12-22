"""Advertise the server on the LAN as ``_homeflix._tcp`` (mDNS / DNS-SD)."""
from __future__ import annotations

import logging
import socket

from zeroconf import IPVersion, ServiceInfo, Zeroconf

from . import __version__

log = logging.getLogger(__name__)

SERVICE_TYPE = "_homeflix._tcp.local."


def lan_ip() -> str:
    """The IPv4 address used to reach the LAN (no packets are sent)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 9))  # any non-local address picks the LAN route
        return s.getsockname()[0]
    except OSError:
        return socket.gethostbyname(socket.gethostname())
    finally:
        s.close()


class Advertiser:
    def __init__(self, name: str, port: int):
        self.name = name
        self.port = port
        self._zc: Zeroconf | None = None
        self._info: ServiceInfo | None = None

    def start(self) -> None:
        ip = lan_ip()
        host = socket.gethostname().split(".")[0]
        self._info = ServiceInfo(
            SERVICE_TYPE,
            f"{self.name} ({host}).{SERVICE_TYPE}",
            addresses=[socket.inet_aton(ip)],
            port=self.port,
            properties={"version": __version__, "api": "/api"},
            server=f"{host}.local.",
        )
        self._zc = Zeroconf(ip_version=IPVersion.V4Only)
        self._zc.register_service(self._info, allow_name_change=True)
        log.info("mDNS: advertising %s on %s:%d", SERVICE_TYPE, ip, self.port)

    def stop(self) -> None:
        if self._zc and self._info:
            try:
                self._zc.unregister_service(self._info)
            finally:
                self._zc.close()
        self._zc = self._info = None
