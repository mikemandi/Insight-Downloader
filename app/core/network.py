"""Use secure DNS for direct YouTube connections when the OS resolver fails."""

from __future__ import annotations

import http.client
import ipaddress
import json
import os
import socket
from time import monotonic
from urllib.parse import urlencode

from urllib3 import HTTPSConnectionPool
from urllib3.connection import HTTPSConnection
from urllib3.exceptions import NameResolutionError, NewConnectionError
from urllib3.util.connection import create_connection
from yt_dlp import YoutubeDL
from yt_dlp.networking._requests import RequestsRH

_YOUTUBE_DOMAINS = (
    "youtube.com", "youtu.be", "youtube-nocookie.com", "googlevideo.com",
    "ytimg.com", "youtubei.googleapis.com", "youtube.googleapis.com",
    "ggpht.com", "yt3.googleusercontent.com",
)


def _resolve(host: str, record_type: int, timeout: float) -> list[str]:
    # Bootstrap the resolver by IP. HTTPSConnection verifies its certificate.
    query = urlencode({"name": host, "type": record_type})
    resolver = http.client.HTTPSConnection("1.1.1.1", timeout=timeout)
    try:
        resolver.request("GET", f"/dns-query?{query}", headers={"Accept": "application/dns-json"})
        response = resolver.getresponse()
        if response.status != 200:
            return []
        result = json.loads(response.read(65536))
        if result.get("Status") != 0:
            return []
        addresses = []
        for record in result.get("Answer", []):
            if record.get("type") == record_type:
                address = ipaddress.ip_address(record["data"])
                if address.is_global and address.version == (4 if record_type == 1 else 6):
                    addresses.append(str(address))
        return addresses
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, AttributeError):
        return []
    finally:
        resolver.close()


class YouTubeHTTPSConnection(HTTPSConnection):
    def _new_conn(self) -> socket.socket:
        try:
            return super()._new_conn()
        except NameResolutionError:
            host = self.host.lower().rstrip(".")
            if not any(host == domain or host.endswith("." + domain) for domain in _YOUTUBE_DOMAINS):
                raise

            # Only the TCP destination changes. urllib3 still uses the original
            # host for HTTP, TLS SNI and certificate verification.
            timeout = self.timeout if isinstance(self.timeout, (float, int)) else 10
            deadline = monotonic() + min(timeout, 10)
            last_error = None
            for record_type in ((1, 28) if socket.has_ipv6 else (1,)):
                remaining = deadline - monotonic()
                if remaining <= 0:
                    break
                for address in _resolve(host, record_type, min(remaining, 3)):
                    remaining = deadline - monotonic()
                    if remaining <= 0:
                        break
                    try:
                        return create_connection(
                            (address, self.port), min(remaining, 3),
                            source_address=self.source_address, socket_options=self.socket_options,
                        )
                    except OSError as exc:
                        last_error = exc
            if last_error:
                raise NewConnectionError(self, f"Could not connect to {host}: {last_error}") from last_error
            raise


class YouTubeHTTPSPool(HTTPSConnectionPool):
    ConnectionCls = YouTubeHTTPSConnection


class YouTubeRequestsRH(RequestsRH):
    RH_KEY = RequestsRH.RH_KEY

    def _create_instance(self, *args, **kwargs):
        session = super()._create_instance(*args, **kwargs)
        # A separate mapping for this direct pool manager. Proxy managers,
        # including SOCKS with remote DNS, retain their own connection classes.
        manager = session.adapters["https://"].poolmanager
        manager.pool_classes_by_scheme = {**manager.pool_classes_by_scheme, "https": YouTubeHTTPSPool}
        return session


class MediaYoutubeDL(YoutubeDL):
    def __init__(self, *args, **kwargs):
        # The desktop app uses its bundled engine. Ignore external plugins,
        # including a browser provider left over from an older installation.
        os.environ["YTDLP_NO_PLUGINS"] = "1"
        super().__init__(*args, **kwargs)

    def build_request_director(self, handlers, preferences=None):
        handlers = (YouTubeRequestsRH if handler is RequestsRH else handler for handler in handlers)
        return super().build_request_director(handlers, preferences)
