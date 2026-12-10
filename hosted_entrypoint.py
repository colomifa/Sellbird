"""Password/session gateway for a single-user Sellbird Railway deployment."""
import hashlib
import hmac
import os
import secrets
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

COOKIE = "__Host-sellbird_session"
CSRF_COOKIE = "__Host-sellbird_csrf"
TTL = 12 * 60 * 60
CSRF_TTL = 10 * 60
PASSWORD = os.environ.get("SELLBIRD_WEB_PASSWORD", "")
SECRET = os.environ.get("SELLBIRD_SESSION_SECRET", "").encode()
if len(PASSWORD.encode()) < 14 or len(SECRET) < 32:
    raise RuntimeError("Set SELLBIRD_WEB_PASSWORD (14+ bytes) and SELLBIRD_SESSION_SECRET (32+ bytes).")
ALLOWED = {x.strip().lower() for x in os.environ.get("SELLBIRD_ALLOWED_HOSTS", "").split(",") if x.strip()}
if os.environ.get("RAILWAY_PUBLIC_DOMAIN"):
    ALLOWED.add(os.environ["RAILWAY_PUBLIC_DOMAIN"].strip().lower())
FAILURES = {}

LOGIN = """<!doctype html><html lang=tr><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><meta name=referrer content=no-referrer><title>Sellbird giriş</title><style>*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;background:#f4f6f8;color:#18212b;font:15px system-ui;padding:24px}.card{width:min(100%,390px);background:white;border:1px solid #e3e7eb;border-radius:16px;padding:30px;box-shadow:0 12px 40px #17202a12}h1{margin:0 0 8px;font-size:24px}p{color:#65717e;line-height:1.5;margin:0 0 24px}label{display:block;font-weight:600;font-size:13px;margin-bottom:8px}input{width:100%;padding:13px;border:1px solid #cfd5dc;border-radius:9px;font:inherit;margin-bottom:16px}button{width:100%;padding:13px;border:0;border-radius:9px;background:#17202a;color:white;font:600 15px system-ui}.error{color:#b42318;margin:-4px 0 14px}</style><body><main class=card><h1>Sellbird</h1><p>Devam etmek için erişim parolanızı girin.</p>{error}<form method=post action=/_login><label for=password>Erişim parolası</label><input id=password name=password type=password autocomplete=current-password required autofocus><button>Giriş yap</button></form></main></body></html>"""


def csrf_signature(payload):
    return hmac.new(SECRET, ("sellbird:csrf:" + payload).encode(), hashlib.sha256).hexdigest()


def make_csrf():
    payload = f"{int(time.time()) + CSRF_TTL}.{secrets.token_urlsafe(24)}"
    return payload + "." + csrf_signature(payload)


def valid_csrf(value):
    try:
        expiry, nonce, supplied = value.split(".", 2)
        expiry = int(expiry)
        payload = f"{expiry}.{nonce}"
        return int(time.time()) <= expiry <= int(time.time()) + CSRF_TTL and hmac.compare_digest(supplied, csrf_signature(payload))
    except (ValueError, TypeError):
        return False


def signature(expiry):
    msg = f"sellbird:v1:{expiry}".encode()
    return hmac.new(SECRET, msg, hashlib.sha256).hexdigest()


def valid_session(value):
    try:
        exp, sig = value.split(".", 1)
        exp = int(exp)
        return int(time.time()) <= exp <= int(time.time()) + TTL + 60 and hmac.compare_digest(sig, signature(exp))
    except (ValueError, TypeError):
        return False


def get_headers(scope):
    out = {}
    for k, v in scope.get("headers", []):
        out.setdefault(k.decode("latin1").lower(), []).append(v.decode("latin1"))
    return out


def get_named_cookie(headers, name):
    for part in headers.get("cookie", [""])[0].split(";"):
        k, sep, v = part.strip().partition("=")
        if sep and k == name:
            return v
    return ""


def get_cookie(headers):
    return get_named_cookie(headers, COOKIE)


def host_ok(value):
    host = value.lower().split(":", 1)[0].strip("[]")
    return bool(host and "," not in host and (host in ALLOWED if ALLOWED else host.endswith(".up.railway.app")))


def origin_ok(value, host):
    try:
        parsed = urlsplit(value)
        return (
            parsed.scheme.lower() in ("https", "http")
            and (parsed.hostname or "").lower() == host
            and parsed.port in (None, 443 if parsed.scheme.lower() == "https" else 80)
            and parsed.username is None
            and parsed.password is None
            and parsed.path in ("", "/")
            and not parsed.query
            and not parsed.fragment
        )
    except ValueError:
        return False


def request_origin_ok(headers, host):
    origin = headers.get("origin", [""])[0].strip()
    if origin and origin.lower() != "null":
        return origin_ok(origin, host)
    referer = headers.get("referer", [""])[0].strip()
    if not referer:
        return False
    try:
        parsed = urlsplit(referer)
        return (parsed.scheme.lower() in ("https", "http")
                and (parsed.hostname or "").lower() == host
                and parsed.port in (None, 443 if parsed.scheme.lower() == "https" else 80))
    except ValueError:
        return False


class HostedGate:
    def __init__(self, app, dashboard):
        self.app, self.dashboard = app, dashboard
        from sellbird.workspace_home import Home
        self.home = Home.for_root(Path(os.environ.get("SELLBIRD_HOME", "/data")), mode="hosted")

    async def reply(self, send, status, body, headers=(), content_type=b"text/html; charset=utf-8"):
        base = [(b"content-type", content_type), (b"content-length", str(len(body)).encode()),
                (b"cache-control", b"no-store"), (b"x-content-type-options", b"nosniff"),
                (b"referrer-policy", b"no-referrer"), (b"x-frame-options", b"DENY")]
        await send({"type": "http.response.start", "status": status, "headers": base + list(headers)})
        await send({"type": "http.response.body", "body": body})

    async def read_body(self, receive):
        parts, size = [], 0
        while True:
            msg = await receive()
            if msg["type"] != "http.request":
                continue
            part = msg.get("body", b"")
            size += len(part)
            if size > 8192:
                raise ValueError("body too large")
            parts.append(part)
            if not msg.get("more_body"):
                return b"".join(parts)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        if scope["type"] != "http":
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
            return
        headers = get_headers(scope)
        method, path = scope.get("method", "GET").upper(), scope.get("path", "")
        host_header = headers.get("host", [""])[0].lower()
        host = host_header.split(":", 1)[0].strip("[]")
        if path == "/healthz" and method in ("GET", "HEAD"):
            return await self.reply(send, 200, b"ok", content_type=b"text/plain")
        if not host_ok(host_header):
            return await self.reply(send, 400, b"Invalid host")
        if path == "/_login" and method == "GET":
            csrf_cookie = f"{CSRF_COOKIE}={make_csrf()}; Path=/; Max-Age={CSRF_TTL}; Secure; HttpOnly; SameSite=Strict"
            return await self.reply(send, 200, LOGIN.replace("{error}", "").encode(),
                                    headers=[(b"set-cookie", csrf_cookie.encode())])
        if path == "/_login" and method == "POST":
            ip = (scope.get("client") or ("unknown",))[0]
            count, start = FAILURES.get(ip, (0, time.monotonic()))
            if time.monotonic() - start > 600:
                count, start = 0, time.monotonic()
            if count >= 5:
                return await self.reply(send, 429, LOGIN.replace("{error}", "<div class=error>Çok fazla deneme. 10 dakika sonra tekrar deneyin.</div>").encode())
            try:
                raw = await self.read_body(receive)
                if not headers.get("content-type", [""])[0].lower().startswith("application/x-www-form-urlencoded"):
                    raise ValueError()
                form = parse_qs(raw.decode(), keep_blank_values=True)
                supplied = form.get("password", [""])[0]
            except (ValueError, UnicodeDecodeError):
                supplied = ""
            origin = headers.get("origin", [""])[0].strip().lower()
            csrf = get_named_cookie(headers, CSRF_COOKIE)
            csrf_valid = valid_csrf(csrf)
            origin_valid = not origin or origin == "null" or origin_ok(origin, host)
            if not origin_valid or not csrf_valid:
                print("Rejected login request: " + repr({"origin_present": bool(origin), "origin_null": origin == "null", "origin_valid": origin_valid, "csrf_cookie_present": bool(csrf), "csrf_valid": csrf_valid}), flush=True)
                return await self.reply(send, 403, b"Invalid login request")
            if not hmac.compare_digest(supplied.encode(), PASSWORD.encode()):
                FAILURES[ip] = (count + 1, start)
                return await self.reply(send, 401, LOGIN.replace("{error}", "<div class=error>Parola hatalı.</div>").encode())
            FAILURES.pop(ip, None)
            expiry = int(time.time()) + TTL
            value = f"{expiry}.{signature(expiry)}"
            cookie = f"{COOKIE}={value}; Path=/; Max-Age={TTL}; Secure; HttpOnly; SameSite=Strict"
            await send({"type": "http.response.start", "status": 303,
                        "headers": [(b"location", b"/"), (b"set-cookie", cookie.encode()),
                                    (b"cache-control", b"no-store"), (b"content-length", b"0")]})
            return await send({"type": "http.response.body", "body": b""})

        origin = headers.get("origin", [""])[0].lower()
        if origin and origin.lower() != "null" and not origin_ok(origin, host):
            return await self.reply(send, 403, b"Cross-origin request refused")
        if method in ("POST", "PUT", "PATCH", "DELETE") and not request_origin_ok(headers, host):
            return await self.reply(send, 403, b"Missing or invalid request origin")
        if not valid_session(get_cookie(headers)):
            if method in ("GET", "HEAD") and path == "/":
                await send({"type": "http.response.start", "status": 303,
                            "headers": [(b"location", b"/_login"), (b"cache-control", b"no-store"), (b"content-length", b"0")]})
                return await send({"type": "http.response.body", "body": b""})
            return await self.reply(send, 401, b"Session expired. <a href='/_login'>Sign in</a>")

        if path == "/static/auth.js" and method == "GET":
            source = (Path(self.dashboard.__file__).parent / "web" / "auth.js").read_text(encoding="utf-8")
            source = "window.SELLBIRD_HOSTED=true;\n" + source
            source = source.replace("function authToken() {", "function authToken() {\n  if (window.SELLBIRD_HOSTED) return 'hosted-session-marker-000000000000000000000000000000000000000000';")
            source = source.replace("o.credentials = 'omit';", "o.credentials = window.SELLBIRD_HOSTED ? 'same-origin' : 'omit';")
            return await self.reply(send, 200, source.encode(), content_type=b"application/javascript; charset=utf-8")

        token = self.dashboard.token_store.get()
        inner_headers = [(k, v) for k, v in scope.get("headers", [])
                         if k.lower() not in (b"host", b"origin", b"authorization", b"sec-fetch-site")]
        inner_headers += [(b"host", b"127.0.0.1:5555"), (b"authorization", ("Bearer " + token).encode()),
                          (b"sec-fetch-site", b"same-origin")]
        if origin:
            inner_headers.append((b"origin", b"http://127.0.0.1:5555"))
        inner = dict(scope)
        inner["headers"] = inner_headers
        from sellbird.workspace_home import use_home
        with use_home(self.home):
            await self.app(inner, receive, send)


def main():
    import uvicorn
    from sellbird.home import seed_home
    root = Path(os.environ.get("SELLBIRD_HOME", "/data")).resolve()
    seed_home(root, Path("/opt/sellbird"))
    (root / "data").mkdir(parents=True, exist_ok=True)
    from sellbird import dashboard
    uvicorn.run(HostedGate(dashboard.app, dashboard), host="0.0.0.0",
                port=int(os.environ.get("PORT", "8080")), log_level="info",
                proxy_headers=False, server_header=False, date_header=False)


if __name__ == "__main__":
    main()
