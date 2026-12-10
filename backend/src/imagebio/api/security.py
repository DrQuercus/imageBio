"""Who is asking, and from where: identity from the reverse proxy, Host allow-list, headers.

``auth_mode = "none"`` is the standalone mode (one local user, loopback only). In ``"proxy"``
mode an authenticating reverse proxy is the only client and passes the identity in headers; the
server is bound so that nobody else can reach it (see :class:`imagebio.core.config.Settings`).
In ``"accounts"`` mode (ADR 017) nothing stands in front: imageBio keeps names and passwords
itself (``admin/accounts.py``), a browser shows who it is with the cookie of its session, and
no header is believed about who is asking, from where, or over what.

"Nobody else" stops at the machine: a loopback address, or the address of a container, can
still be reached by every account of the computer it is on. Where such accounts exist, the
proxy and the server share a secret (environment variable ``IMAGEBIO_PROXY_SECRET``) that the
proxy adds to every request (header ``X-Imagebio-Proxy-Secret``): without it nothing is
believed, and nothing is served but the open routes.
"""

from __future__ import annotations

import hmac
import ipaddress
import json
import re
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any, Final

from starlette.requests import Request

from imagebio.admin.keys import PREFIX as KEY_PREFIX
from imagebio.core.config import Settings, is_loopback_host
from imagebio.core.errors import AccessDeniedError, ImageBioError
from imagebio.fs.roots import LOCAL_USER, User

__all__ = [
    "KEPT_FOR",
    "MIN_PROXY_SECRET",
    "PROXY_SECRET_HEADER",
    "PROXY_SECRET_VARIABLE",
    "SESSION_COOKIE",
    "AuthenticationRequired",
    "PasswordChangeRequired",
    "SecurityMiddleware",
    "SignInRequired",
    "current_user",
    "session_token",
    "session_user",
]

PROXY_SECRET_VARIABLE: Final = "IMAGEBIO_PROXY_SECRET"  # noqa: S105 - the name of a variable
PROXY_SECRET_HEADER: Final = "X-Imagebio-Proxy-Secret"  # noqa: S105 - the name of a header
MIN_PROXY_SECRET: Final = 24  # characters: it is generated, never typed
SESSION_COOKIE: Final = "imagebio_session"

_LOOPBACK_NAMES: Final = frozenset({"localhost", "127.0.0.1", "[::1]"})
#: What tells one person from another in a request: an answer a browser may keep without asking
#: again (``max-age``) is kept under these (``Vary``), so that it is not shown to the next person
#: who uses that browser.
KEPT_FOR: Final = "Cookie, Authorization"
_NAME: Final = re.compile(r"[^\x00-\x1f\x7f,]{1,256}")
#: Shown to a browser that asks for a page under a name the server does not answer under.
_FORBIDDEN_HOST_PAGE: Final = (
    '<!doctype html>\n<html lang="fr">\n<meta charset="utf-8">\n<title>imageBio</title>\n'
    "<h1>imageBio ne r\u00e9pond pas sous ce nom</h1>\n"
    "<p>Utilisez l'adresse du serveur telle qu'on vous l'a donn\u00e9e "
    "(par exemple <code>http://192.168.1.20</code>).</p>\n"
    "<p>Si vous administrez ce serveur\u00a0: ajoutez ce nom \u00e0 <code>allowed_hosts</code>, "
    "section <code>[server]</code> du fichier de configuration, puis red\u00e9marrez imageBio.</p>\n"
    "</html>\n"
).encode()
_MAX_GROUPS: Final = 256
_SECURITY_HEADERS: Final = (
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
    (b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'"),
    (b"cross-origin-resource-policy", b"same-origin"),
)
_OPEN_PATHS: Final = frozenset({"/healthz"})
_SAFE_METHODS: Final = frozenset({"GET", "HEAD", "OPTIONS"})
_KEY_METHODS: Final = frozenset({"GET", "HEAD"})
_BEARER: Final = "bearer "
_DEFAULT_PORTS: Final = {"http": "80", "https": "443"}
_SECRET_HEADER: Final = PROXY_SECRET_HEADER.lower().encode()

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]


class AuthenticationRequired(ImageBioError):
    """The reverse proxy did not provide the identity of the user."""

    status = 401
    code = "authentication_required"


class SignInRequired(ImageBioError):
    """Built-in accounts: no session, or one that ended."""

    status = 401
    code = "sign_in_required"


class PasswordChangeRequired(ImageBioError):
    """Built-in accounts: the password was given by an administrator, and opens nothing but
    the choice of one's own."""

    status = 403
    code = "password_change_required"


def key_of(value: str) -> str | None:
    """The personal key an Authorization header holds (``Bearer ibk_…``), or None. The one
    reading of the header, for the middleware and for the identity alike."""
    if value[: len(_BEARER)].lower() != _BEARER:
        return None
    key = value[len(_BEARER) :].strip(" \t")
    return key if key.startswith(KEY_PREFIX) else None


def personal_key(request: Request) -> str | None:
    """The personal key a request carries (``Authorization: Bearer ibk_…``), or None. Several
    Authorization headers with a key among them are no identity at all."""
    values = request.headers.getlist("authorization")
    keys = [k for k in map(key_of, values) if k is not None]
    if not keys:
        return None
    if len(values) != 1:
        raise AuthenticationRequired("authentication required")
    return keys[0]


def session_token(request: Request) -> str | None:
    """What the session cookie of a request holds, if it has one."""
    return request.cookies.get(SESSION_COOKIE)


def session_user(request: Request, settings: Settings, *, temporary_too: bool = False) -> User:
    """The user whose session a request carries (built-in accounts). Groups and the
    administrator role are those of the settings page and of the file: no header gives any."""
    accounts = getattr(request.app.state, "accounts", None)
    token = session_token(request)
    found = accounts.session(token) if accounts is not None and token is not None else None
    if found is None:
        raise SignInRequired("sign in first")
    if found.temporary and not temporary_too:
        raise PasswordChangeRequired("choose a password of your own first")
    store = getattr(request.app.state, "store", None)
    if store is None:
        return User(
            found.name, frozenset(), admin=found.name in settings.admins, password_id=found.password_id
        )
    store.refresh()
    store.saw(found.name, frozenset())
    return User(
        found.name,
        store.groups_of(found.name),
        admin=store.is_admin(found.name, frozenset()),
        password_id=found.password_id,
    )


def proxy_groups(request: Request, settings: Settings) -> frozenset[str]:
    """The groups the proxy gives the user of a request (none without a proxy: a header that
    names groups is then whatever the sender wrote)."""
    if settings.auth_mode != "proxy":
        return frozenset()
    given = request.headers.getlist(settings.groups_header)
    return frozenset(g.strip() for g in (given[0] if len(given) == 1 else "").split(",") if g.strip())


def _key_user(request: Request, settings: Settings, key: str) -> User:
    """The user a personal key stands for: its owner, reading only (ADR 015)."""
    keys = getattr(request.app.state, "keys", None)
    found = keys.check(key) if keys is not None else None
    # a key and an identity from the proxy, or a session, together: no telling which is meant
    other = (
        session_token(request) is not None
        if settings.auth_mode == "accounts"
        else bool(request.headers.getlist(settings.user_header))
    )
    if found is None or other:
        raise AuthenticationRequired("authentication required")
    accounts = getattr(request.app.state, "accounts", None)
    if accounts is not None:
        # A key is worth what the password it was made under is worth: once the account has
        # another one (changed, given again, on the command line or by another server), or is
        # gone, the key opens nothing. Revoking the keys when the password changes is not
        # enough: a session that is about to end can still make one in between.
        current = accounts.password_id(found.user)
        if not current or found.account is None or not hmac.compare_digest(found.account, current):
            raise AuthenticationRequired("authentication required")
    if request.method not in _KEY_METHODS:
        raise AccessDeniedError("a personal key only reads")
    store = getattr(request.app.state, "store", None)
    if store is not None:
        store.refresh()  # another server on the same state directory may have taken a group away
    given = store.groups_of(found.user) if store is not None else frozenset()
    return User(found.user, frozenset(found.groups) | given, admin=False, by_key=True)


def current_user(request: Request, settings: Settings) -> User:
    """The user of a request. Raises :class:`AuthenticationRequired` in proxy mode when the
    identity header is missing, malformed or sent more than once (an ambiguous identity is no
    identity).

    The groups are those the proxy gives, and those an administrator gave the user in the
    settings page (``admin/store.py``); so is the administrator role, besides the file's."""
    if settings.auth_mode == "none":
        return LOCAL_USER
    key = personal_key(request)
    if key is not None:
        return _key_user(request, settings, key)
    if settings.auth_mode == "accounts":
        return session_user(request, settings)
    names = request.headers.getlist(settings.user_header)
    if len(names) != 1 or not _NAME.fullmatch(names[0].strip(" \t")):
        raise AuthenticationRequired("authentication required")
    group_headers = request.headers.getlist(settings.groups_header)
    if len(group_headers) > 1:
        raise AuthenticationRequired("authentication required")
    groups = [g.strip() for g in (group_headers[0] if group_headers else "").split(",") if g.strip()]
    if len(groups) > _MAX_GROUPS:
        raise AuthenticationRequired("authentication required")
    # spaces and tabs only: "alice" followed by a no-break space is not "alice"
    name, given = names[0].strip(" \t"), frozenset(groups)
    if not name:
        raise AuthenticationRequired("authentication required")
    store = getattr(request.app.state, "store", None)
    if store is None:  # an application without a settings page: the file alone
        return User(name, given, admin=name in settings.admins or bool(settings.admin_groups & given))
    store.refresh()  # another server on the same state directory may have changed a role
    store.saw(name, given)
    return User(name, given | store.groups_of(name), admin=store.is_admin(name, given))


def host_name(header: str) -> str:
    """The host of a ``Host`` header, without port, lower-case, without a trailing dot."""
    host = header.strip().lower()
    if host.startswith("["):
        end = host.find("]")
        return host[: end + 1] if end > 0 else host
    host = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
    return host.rstrip(".")


def is_address(name: str) -> bool:
    """Whether a host, as :func:`host_name` gives it, is an address written out or a name of
    this computer itself. A page of another site cannot be served under either: its own name
    is what the browser sends, wherever that name was made to point."""
    if name in _LOOPBACK_NAMES:
        return True
    try:
        ipaddress.ip_address(name[1:-1] if name.startswith("[") and name.endswith("]") else name)
    except ValueError:
        return False
    return True


def host_and_port(authority: str) -> tuple[str, str]:
    """The host (as :func:`host_name` gives it) and the port of ``host[:port]``; the port is
    empty when it is not written."""
    text = authority.strip().lower()
    name = host_name(text)
    rest = text[text.find("]") + 1 :] if text.startswith("[") else text
    port = rest.rsplit(":", 1)[1] if rest.count(":") == 1 else ""
    return name, port


class SecurityMiddleware:
    """Refuses foreign ``Host`` headers (DNS rebinding), refuses requests that change something
    when another site sent them, and adds the security headers.

    The Host check is enforced when the server is bound to loopback (the allowed names are then
    the loopback names plus ``settings.allowed_hosts``) or when ``allowed_hosts`` is configured.
    With built-in accounts it is always enforced, since the sign-in page is then what the
    network reaches: until ``allowed_hosts`` says under which names, the server answers under
    an address (``192.168.1.20``) or a name of this computer itself, never under a name that
    somebody else could have pointed at it.

    Requests other than GET and HEAD carry no secret of their own (the identity comes from the
    reverse proxy, or there is none in standalone mode), so a page of another site could send
    them on behalf of a user. A browser says where such a request comes from (``Origin``,
    ``Sec-Fetch-Site``): it is refused unless it comes from this application, which means the
    same host *and the same port* (another program on this computer, or another service of
    the same machine, is another origin), and the same scheme when it is known.

    Behind a reverse proxy the application is known by the ``Host`` the proxy passes on, by
    ``X-Forwarded-Host`` when the proxy rewrites ``Host``, or by the public names of
    ``allowed_hosts``; its scheme by ``X-Forwarded-Proto``.
    """

    def __init__(
        self,
        app: Callable[[Scope, Receive, Send], Awaitable[None]],
        settings: Settings,
        metrics_token: str | None = None,
        proxy_secret: str | None = None,
    ) -> None:
        self.app = app
        #: What the proxy must present with every request (proxy mode only); None: nothing.
        self.proxy_secret = proxy_secret.encode() if proxy_secret and settings.auth_mode == "proxy" else None
        loopback = is_loopback_host(settings.host)
        self.allowed = (_LOOPBACK_NAMES | settings.allowed_hosts) if loopback else settings.allowed_hosts
        self.enforce = loopback or bool(settings.allowed_hosts)
        self.proxied = settings.auth_mode == "proxy"
        #: Built-in accounts, reachable from the network, no name given: addresses only.
        self.by_address = settings.auth_mode == "accounts" and not self.enforce
        # a scraper with the metrics token asks by whatever name it knows the server under
        self.open_paths = _OPEN_PATHS | ({"/metrics"} if settings.metrics and metrics_token else set())
        self.public_names = settings.allowed_hosts

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                present = {name.lower() for name, _ in headers}
                headers += [(k, v) for k, v in _SECURITY_HEADERS if k not in present]
                message["headers"] = headers
            await send(message)

        async def refuse(code: str, message: str, status: int = 403) -> None:
            body = json.dumps({"error": {"code": code, "message": message}}).encode()
            await send_with_headers(
                {
                    "type": "http.response.start",
                    "status": status,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(body)).encode()),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})

        hosts = [value.decode("latin-1") for name, value in scope["headers"] if name == b"host"]
        known_host = len(hosts) == 1 and (
            is_address(host_name(hosts[0])) if self.by_address else host_name(hosts[0]) in self.allowed
        )
        if (self.enforce or self.by_address) and scope["path"] not in self.open_paths and not known_host:
            if scope["method"] == "GET" and any(
                name == b"accept" and b"text/html" in value for name, value in scope["headers"]
            ):
                # somebody typed this name in a browser: say what to do, in words (the page
                # holds nothing of the request, and no script)
                await send_with_headers(
                    {
                        "type": "http.response.start",
                        "status": 403,
                        "headers": [
                            (b"content-type", b"text/html; charset=utf-8"),
                            (b"content-length", str(len(_FORBIDDEN_HOST_PAGE)).encode()),
                            (b"cache-control", b"no-store"),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": _FORBIDDEN_HOST_PAGE})
                return
            await refuse(
                "forbidden_host",
                "this server does not answer under this name: use its address, or have the name "
                "added to server.allowed_hosts",
            )
            return
        if self.proxy_secret is not None and scope["path"] not in self.open_paths:
            # not from the proxy: neither its identity headers nor what it says of the outside
            # can be believed
            given = [value for name, value in scope["headers"] if name == _SECRET_HEADER]
            if len(given) != 1 or not hmac.compare_digest(given[0], self.proxy_secret):
                await refuse("authentication_required", "authentication required", 401)
                return
        carries_key = any(
            name == b"authorization" and key_of(value.decode("latin-1")) is not None
            for name, value in scope["headers"]
        )
        if carries_key and scope["method"] not in _KEY_METHODS:
            # checked again where the identity is made: a key never writes
            await refuse("read_only_key", "a personal key only reads")
            return
        if carries_key and self.proxied and not scope["path"].startswith("/api/"):
            # a key reads the API, nothing else: the pages and their files are for people who
            # signed in (the proxy lets a key through without a password)
            await refuse("authentication_required", "a personal key only reads the API", 401)
            return
        if scope["method"] not in _SAFE_METHODS and not self._same_site(scope, hosts):
            await refuse("cross_site_request", "cross-site request refused")
            return
        await self.app(scope, receive, send_with_headers)

    def _same_site(self, scope: Scope, hosts: list[str]) -> bool:
        """Whether a request that changes something comes from this application. A client that
        is not a browser sends neither header and is let through: it has no user to betray."""
        headers = {name: value.decode("latin-1") for name, value in scope["headers"]}
        site = headers.get(b"sec-fetch-site")
        if site is not None and site.strip().lower() not in ("same-origin", "none"):
            return False
        origin = headers.get(b"origin")
        if origin is None:
            return True
        scheme, separator, authority = origin.strip().lower().partition("://")
        if not separator or scheme not in _DEFAULT_PORTS or "/" in authority or "@" in authority:
            return False  # "null", or not an origin at all
        name, port = host_and_port(authority)
        port = port or _DEFAULT_PORTS[scheme]
        # what this application is called from outside: scheme (when known), names and ports
        own_scheme: str | None = str(scope.get("scheme", "http"))
        own = list(hosts)
        if self.proxied:  # the proxy is the only client: what it says of the outside is trusted
            forwarded = headers.get(b"x-forwarded-proto", "").split(",")[0].strip().lower()
            own_scheme = forwarded if forwarded in _DEFAULT_PORTS else None
            own += [h for h in headers.get(b"x-forwarded-host", "").split(",") if h.strip()]
            own += sorted(self.public_names)
        if own_scheme is not None and scheme != own_scheme:
            return False
        default = _DEFAULT_PORTS.get(own_scheme or scheme, "")
        return any((name, port) == (n, p or default) for n, p in map(host_and_port, own))
