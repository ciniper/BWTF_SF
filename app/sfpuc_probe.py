"""Temporary preview-only test of the same HTTPS endpoint used by Today."""
import http.client
import ipaddress
import json
import os
import socket
import ssl
import threading
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from urllib.parse import urlsplit

import requests
from flask import abort, request

from shared.sfpuc_api import SFPUCRealTimeAPI

_expires = datetime(2026, 12, 22, 19, 20, tzinfo=timezone.utc)
_lock = threading.Lock()
_next = 0.0


def measure():
    record = {"region": os.getenv("VERCEL_REGION"), "requests": requests.__version__}
    start = time.monotonic()

    def elapsed():
        return round((time.monotonic() - start) * 1000, 1)

    # The address observed by this control may differ from the one SFPUC sees.
    try:
        with requests.get("https://checkip.amazonaws.com/", timeout=3, allow_redirects=False) as r:
            r.raise_for_status()
            record["control_ip"] = str(ipaddress.ip_address(r.text.strip()))
    except (requests.RequestException, ValueError) as exc:
        record["control_error"] = type(exc).__name__
    record["control_ms"] = elapsed()

    api = SFPUCRealTimeAPI()
    url = urlsplit(api.API_URL)
    host = url.hostname
    phase = "dns"
    start = time.monotonic()
    try:
        answers = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        record["dns_ms"] = elapsed()
        record["answers"] = [a[4][0] for a in answers]
        family, kind, proto, _, addr = answers[0]
        phase = "tcp"
        start = time.monotonic()
        with socket.socket(family, kind, proto) as sock:
            sock.settimeout(6)
            sock.connect(addr)
            record["tcp_ms"] = elapsed()
            phase = "tls"
            context = ssl.create_default_context(cafile=requests.certs.where())
            start = time.monotonic()
            with context.wrap_socket(sock, server_hostname=host) as tls:
                record["tls_ms"] = elapsed()
                record["tls"] = tls.version()
                phase = "http"
                start = time.monotonic()
                agent = api.session.headers["User-Agent"]
                tls.sendall((f"GET {url.path} HTTP/1.1\r\nHost: {host}\r\n"
                             f"User-Agent: {agent}\r\nConnection: close\r\n\r\n").encode("ascii"))
                with http.client.HTTPResponse(tls) as response:
                    response.begin()
                    record["status"] = response.status
                    body = response.read(1024 * 1024)
                    record["http_ms"] = elapsed()
                phase = "parse"
                rows = json.loads(ET.fromstring(body).text or "[]")
                record["rows"] = len(rows) if isinstance(rows, list) else None
    except Exception as exc:
        record.update(failed_at=phase, elapsed_ms=elapsed(), error=type(exc).__name__,
                      errno=getattr(exc, "errno", None))
    finally:
        api.session.close()
    return record


def probe():
    global _next
    if request.method != "GET" or datetime.now(timezone.utc) >= _expires:
        abort(404)
    with _lock:
        if time.monotonic() < _next:
            abort(429)
        _next = time.monotonic() + 10
    result = measure()
    print("SFPUC_DIAG " + json.dumps(result), flush=True)
    return {"recorded": True}, 200, {"Cache-Control": "private, no-store"}
