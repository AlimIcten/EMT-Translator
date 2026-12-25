"""
EMT Translator - Standart Kütüphane Tabanlı Thread-Safe HTTP/HTTPS Keep-Alive Bağlantı Havuzu
Her API çağrısında ve web kazıma işleminde tekrar tekrar TCP + TLS el sıkışması (handshake)
yapılmasını önler; mevcut açık TLS soketlerini yeniden kullanarak gecikmeyi düşürür.
"""

import http.client
import json
import select
import ssl
import threading
import time
import urllib.parse
from typing import Dict, List, Optional, Tuple

from .tls import create_verified_context

_POOL_LOCK = threading.Lock()
_CONN_POOL: Dict[Tuple[str, int], List[http.client.HTTPSConnection]] = {}
_CONN_RELEASED_AT: Dict[int, float] = {}
_MAX_CONNS_PER_HOST = 4
_MAX_IDLE_SECONDS = 30.0


def _drain_tls_post_handshake(sock: ssl.SSLSocket) -> bool:
    """Handle non-application TLS 1.3 records (e.g. NewSessionTicket) on an idle socket.

    Returns True only when the socket stays alive with no unread application data.
    """
    prev_timeout = sock.gettimeout()
    try:
        sock.settimeout(0.0)
        chunk = sock.recv(1)
        # Empty chunk means clean EOF (server closed); non-empty means unexpected app data.
        return False if chunk == b"" or chunk else False
    except (ssl.SSLWantReadError, BlockingIOError):
        # OpenSSL processed post-handshake control records (such as NewSessionTicket)
        # and no application data is pending — the socket is clean and reusable.
        return True
    except (ssl.SSLError, OSError):
        return False
    finally:
        try:
            sock.settimeout(prev_timeout)
        except OSError:
            pass


def _is_idle_socket_usable(conn: http.client.HTTPSConnection) -> bool:
    sock = conn.sock
    if sock is None:
        return False
    try:
        fileno = sock.fileno()
        if not isinstance(fileno, int):
            return True
        if fileno < 0:
            return False
        if hasattr(select, "poll"):
            poller = select.poll()
            poller.register(fileno, select.POLLIN | select.POLLERR | select.POLLHUP)
            events = poller.poll(0)
            if not events:
                return True
            mask = events[0][1]
            if mask & (select.POLLERR | select.POLLHUP):
                return False
            if (mask & select.POLLIN) and isinstance(sock, ssl.SSLSocket):
                return _drain_tls_post_handshake(sock)
            return False
        readable, _, errored = select.select([sock], [], [sock], 0.0)
        if errored:
            return False
        if readable:
            if isinstance(sock, ssl.SSLSocket):
                return _drain_tls_post_handshake(sock)
            return False
        return True
    except (OSError, ValueError, TypeError):
        return False


def _acquire_conn(host: str, port: int, timeout: float) -> http.client.HTTPSConnection:
    key = (host, port)
    now = time.monotonic()
    stale: List[http.client.HTTPSConnection] = []
    chosen: Optional[http.client.HTTPSConnection] = None
    with _POOL_LOCK:
        bucket = _CONN_POOL.get(key)
        while bucket:
            conn = bucket.pop()
            released_at = _CONN_RELEASED_AT.pop(id(conn), None)
            if (
                conn.sock is None
                or (released_at is not None and (now - released_at) > _MAX_IDLE_SECONDS)
                or not _is_idle_socket_usable(conn)
            ):
                stale.append(conn)
                continue
            chosen = conn
            break
    for old in stale:
        try:
            old.close()
        except Exception:
            pass
    if chosen is not None:
        chosen.timeout = timeout
        if chosen.sock is not None:
            chosen.sock.settimeout(timeout)
        setattr(chosen, "_emt_reused", True)
        return chosen
    conn = http.client.HTTPSConnection(
        host,
        port,
        timeout=timeout,
        context=create_verified_context(),
    )
    setattr(conn, "_emt_reused", False)
    return conn


def close_all():
    """Havuzdaki tüm boşta bekleyen HTTP/HTTPS bağlantılarını kapatır."""
    conns: List[http.client.HTTPSConnection] = []
    with _POOL_LOCK:
        for bucket in _CONN_POOL.values():
            conns.extend(bucket)
        _CONN_POOL.clear()
        _CONN_RELEASED_AT.clear()
    for conn in conns:
        try:
            conn.close()
        except Exception:
            pass


def _release_conn(host: str, port: int, conn: http.client.HTTPSConnection):
    if conn.sock is None:
        return
    key = (host, port)
    now = time.monotonic()
    with _POOL_LOCK:
        bucket = _CONN_POOL.setdefault(key, [])
        if len(bucket) < _MAX_CONNS_PER_HOST:
            bucket.append(conn)
            _CONN_RELEASED_AT[id(conn)] = now
            return
    try:
        conn.close()
    except Exception:
        pass


def pooled_request_bytes(
    method: str,
    url: str,
    headers: Dict[str, str],
    body: Optional[bytes] = None,
    timeout: float = 30.0,
    max_bytes: int = 8 * 1024 * 1024,
) -> Tuple[int, Dict[str, str], bytes]:
    """Keep-Alive destekli hızlı HTTPS isteği gönderir; soket koptuysa otomatik yeniler."""
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Geçerli bir HTTPS URL gerekli")
    if max_bytes < 0:
        raise ValueError("max_bytes negatif olamaz")
    host = parsed.hostname or ""
    port = parsed.port or 443
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"

    req_headers = dict(headers)
    req_headers.setdefault("Connection", "keep-alive")
    if body is not None:
        req_headers["Content-Length"] = str(len(body))

    # Idempotent methods always retry once on a fresh connection.
    # Non-idempotent methods (e.g. POST) retry once ONLY when a reused keep-alive socket
    # fails before the request was accepted (BrokenPipe/ConnectionReset on write, or
    # RemoteDisconnected on response header read from a stale pooled connection).
    is_idempotent = method.upper() in {"GET", "HEAD", "OPTIONS"}
    for attempt in range(2):
        conn = _acquire_conn(host, port, timeout)
        reused = getattr(conn, "_emt_reused", False) is True
        request_sent = False
        try:
            conn.request(method, path, body=body, headers=req_headers)
            request_sent = True
            resp = conn.getresponse()
            status = resp.status
            resp_headers = {k.lower(): v for k, v in resp.getheaders()}
            data = resp.read(max_bytes + 1)
            if len(data) > max_bytes:
                conn.close()
                from .logger import mask_url
                raise OverflowError(f"Yanıt boyutu sınırı aşıldı: {mask_url(url)}")

            conn_hdr = resp_headers.get("connection", "").lower()
            if "close" in conn_hdr or resp.will_close:
                conn.close()
            else:
                _release_conn(host, port, conn)
            return status, resp_headers, data
        except OverflowError:
            raise
        except Exception as exc:
            try:
                conn.close()
            except Exception:
                pass
            can_retry_stale_post = (
                attempt == 0
                and reused
                and (
                    (not request_sent and isinstance(exc, (BrokenPipeError, ConnectionResetError, http.client.RemoteDisconnected)))
                    or (request_sent and isinstance(exc, http.client.RemoteDisconnected))
                )
            )
            if (is_idempotent and attempt == 0) or can_retry_stale_post:
                continue
            raise
        except BaseException:
            try:
                conn.close()
            except Exception:
                pass
            raise
    raise RuntimeError(f"İstek başarısız: {url}")
