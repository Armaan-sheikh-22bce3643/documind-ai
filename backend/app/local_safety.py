import logging
import os
from asyncio import timeout
from time import perf_counter
from urllib.parse import urlsplit
from uuid import uuid4

from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import ClientDisconnect
from starlette.responses import JSONResponse

logger = logging.getLogger("uvicorn.error").getChild("documind")
JSON_LIMIT = 16 * 1024
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
SAFE_METHODS = {"GET", "HEAD", "OPTIONS", "POST"}


def _local_address(value: str, *, origin: bool = False) -> bool:
    try:
        parts = urlsplit(value if origin else f"//{value}")
        # Accessing port also rejects malformed or out-of-range ports.
        port = parts.port
        return (
            parts.hostname in LOCAL_HOSTS and parts.username is None
            and not (parts.path or parts.query or parts.fragment)
            and (port is None or port > 0)
            and (not origin or parts.scheme in {"http", "https"})
        )
    except ValueError:
        return False


def _trusted_addresses(setting: str, *, origin: bool = False) -> frozenset[str]:
    raw = os.getenv(setting)
    if raw is None:
        return frozenset()
    values = frozenset(value.strip().lower() for value in raw.split(","))
    if not all(_local_address(value, origin=origin) for value in values):
        raise ValueError(f"{setting} must contain only local addresses.")
    return values


class LocalSafetyMiddleware:
    """Admit bounded local operations before reading request bodies or opening database sessions."""

    def __init__(self, app):
        self.app = app
        self.active: set[str] = set()
        self.trusted_hosts = _trusted_addresses("DOCUMIND_TRUSTED_HOSTS")
        self.trusted_origins = _trusted_addresses("DOCUMIND_TRUSTED_ORIGINS", origin=True)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = uuid4().hex
        scope.setdefault("state", {})["request_id"] = request_id
        headers = Headers(scope=scope)
        path, method = scope["path"], scope["method"]
        api_request = path == "/api" or path.startswith("/api/")
        upload = path.rstrip("/") == "/api/documents/upload"
        started = perf_counter()
        status = 500
        response_started = False
        category = "internal"
        slot = None

        async def reply(message):
            nonlocal status, category, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status = message["status"]
                category = scope["state"].get("error_category", {
                    400: "bad_request", 403: "local_boundary", 404: "not_found", 408: "request_timeout",
                    409: "conflict", 413: "size_limit", 414: "uri_limit", 415: "media_type", 422: "validation",
                    500: "internal", 502: "model_response", 503: "unavailable", 504: "timeout",
                }.get(status, "ok" if status < 400 else "http_error"))
                response_headers = MutableHeaders(scope=message)
                response_headers["X-Request-ID"] = request_id
                response_headers.setdefault("X-Frame-Options", "DENY")
                if api_request:
                    response_headers.setdefault("Cache-Control", "no-store")
                    response_headers.setdefault("X-Content-Type-Options", "nosniff")
            await send(message)

        async def reject(code, detail, extra_headers=None):
            await JSONResponse({"detail": detail}, status_code=code, headers=extra_headers)(scope, receive, reply)

        try:
            hosts = headers.getlist("host")
            if len(hosts) != 1 or not _local_address(hosts[0]) or (
                self.trusted_hosts and hosts[0].lower() not in self.trusted_hosts
            ):
                await reject(403, "Use the local DocuMind AI address.")
                return
            origins = headers.getlist("origin")
            if api_request and (
                headers.get("sec-fetch-site") == "cross-site" or
                len(origins) > 1 or (origins and (
                    not _local_address(origins[0], origin=True) or
                    (self.trusted_origins and origins[0].lower() not in self.trusted_origins)
                ))
            ):
                await reject(403, "Cross-site API access is unavailable.")
                return
            if api_request and len(path) + len(scope.get("query_string", b"")) > 4096:
                await reject(414, "The request URL is too long.")
                return
            if api_request and method == "POST":
                slot = "processing"
            elif api_request and method == "GET" and path.rstrip("/").endswith("/export"):
                slot = "export"
            if slot is not None:
                if slot in self.active:
                    slot = None
                    scope["state"]["error_category"] = "busy"
                    await reject(503, "DocuMind AI is busy. Try again in a few seconds.", {"Retry-After": "5"})
                    return
                self.active.add(slot)

            if api_request and method == "POST" and not upload:
                # Replay just one small, bounded body. Downstream disconnect checks still use the live channel.
                body = bytearray()
                try:
                    async with timeout(10):
                        while True:
                            message = await receive()
                            if message["type"] == "http.disconnect":
                                raise ClientDisconnect
                            chunk = message.get("body", b"")
                            if len(body) + len(chunk) > JSON_LIMIT:
                                await reject(413, "The request exceeds the JSON body limit.")
                                return
                            body.extend(chunk)
                            if not message.get("more_body", False):
                                break
                except TimeoutError:
                    await reject(408, "The request body took too long to arrive.")
                    return
                replayed = False

                async def replay():
                    nonlocal replayed
                    if replayed:
                        return await receive()
                    replayed = True
                    return {"type": "http.request", "body": bytes(body), "more_body": False}

                await self.app(scope, replay, reply)
            else:
                await self.app(scope, receive, reply)
        except ClientDisconnect:
            status, category = 499, "client_disconnected"
        except RecursionError:
            if response_started:
                raise
            await reject(422, "The request exceeds the supported nesting depth.")
        except Exception:
            if response_started:
                raise
            await reject(500, "The service could not complete the request.")
        finally:
            if slot is not None:
                self.active.remove(slot)
            if api_request or status >= 400:
                route = getattr(scope.get("route"), "path", "unmatched")
                safe_method = method if method in SAFE_METHODS else "OTHER"
                logger.info("request id=%s method=%s route=%s status=%s category=%s duration_ms=%d",
                            request_id, safe_method, route, status, category, (perf_counter() - started) * 1000)
