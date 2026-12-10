"""Signing in and out, and one's own password, with built-in accounts (ADR 017).

``GET /api/session`` is what the page asks first: who is signed in, if anybody.
``POST /api/session`` signs in (a name and a password, a cookie in return), ``DELETE`` signs
out, ``PUT /api/me/password`` changes one's password.

Passwords are guessed by programs, so attempts are counted (:class:`Attempts`): by address,
by name from an address, and by name whatever the address. A counter is never dropped while
it still counts: when there is no room for another one, the attempt is refused. And hashing a
password takes a processor and 32 MiB for a tenth of a second, so only a few are hashed at
once and a few more wait (:class:`_Hashing`); the others are told to come back.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import math
import threading
import time
import weakref
from collections import deque
from collections.abc import Callable, Sequence
from typing import Any, Final, TypeVar

from fastapi import FastAPI, Request
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool

from imagebio.admin.accounts import SESSION_MAX_S, AccountStore, normal_name, same_password
from imagebio.admin.keys import KeyStore
from imagebio.api.admin import json_body
from imagebio.api.security import SESSION_COOKIE, session_token, session_user
from imagebio.core.config import Settings
from imagebio.core.errors import ImageBioError, InvalidRequestError

__all__ = ["Attempts", "BadCredentials", "address_key", "register_session_routes"]

log = logging.getLogger("imagebio.session")

#: Attempts allowed in a window, by what is counted. "pair": one name from one address (somebody
#: who forgot); "address": everything from one address (a program trying names); "name": one
#: name whatever the address (a program that changes address); "change": the current password
#: asked again from a session.
_LIMITS: Final = {"pair": 8, "address": 30, "name": 40, "change": 8}
_WINDOW_S: Final = 300.0
#: What a success starts afresh. The others keep what was counted, less the attempt that
#: succeeded: signing in with one's own account does not wipe the count of an address.
_AFRESH: Final = frozenset({"pair", "change"})
_MAX_COUNTED: Final = 10_000
_HASHING_AT_ONCE: Final = 2
_HASHING_WAITING: Final = 16
_T = TypeVar("_T")


class BadCredentials(ImageBioError):
    """The same answer for a name that does not exist and for a wrong password."""

    status = 401
    code = "bad_credentials"


class TooManyAttempts(ImageBioError):
    status = 429
    code = "too_many_attempts"

    def __init__(self, message: str, wait_s: float) -> None:
        super().__init__(message)
        self.wait_s = wait_s


class _Busy(Exception):
    """Too many passwords are being checked already."""


class Attempts:
    """Attempts counted over a sliding window, by ``(kind, value)``."""

    def __init__(
        self,
        limits: dict[str, int] | None = None,
        window_s: float = _WINDOW_S,
        clock: Callable[[], float] = time.monotonic,
        *,
        room: int | None = None,
        afresh: frozenset[str] = _AFRESH,
    ) -> None:
        self.limits = dict(limits or _LIMITS)
        self.window_s = window_s
        self.room = _MAX_COUNTED if room is None else room
        self.afresh = afresh
        self._clock = clock
        self._lock = threading.Lock()
        self._times: dict[tuple[str, str], deque[float]] = {}

    def begin(self, who: Sequence[tuple[str, str]]) -> float:
        """Count an attempt under each of ``who``. 0 when it may go on; otherwise how long to
        wait (seconds), and nothing was counted."""
        with self._lock:
            now = self._clock()
            wait = 0.0
            for key in who:
                times = self._times.get(key)
                if times is None:
                    continue
                while times and now - times[0] >= self.window_s:
                    times.popleft()
                if len(times) >= self.limits[key[0]]:
                    wait = max(wait, times[0] + self.window_s - now)
            if wait > 0:
                return wait
            new = [key for key in who if key not in self._times]
            if len(self._times) + len(new) > self.room:
                self._forget(now)
            if len(self._times) + len(new) > self.room:
                # No room, and every counter still counts: dropping one would give whoever is
                # counted there a fresh start. Refused until the oldest attempts are forgotten.
                soonest = min(times[-1] for times in self._times.values())
                return max(1.0, soonest + self.window_s - now)
            for key in who:
                self._times.setdefault(key, deque()).append(now)
            return 0.0

    def _forget(self, now: float) -> None:
        """Drop the counters that no longer count anything (the lock is held)."""
        for key in [k for k, times in self._times.items() if not times or now - times[-1] >= self.window_s]:
            del self._times[key]

    def undo(self, who: Sequence[tuple[str, str]]) -> None:
        """The attempt just counted under ``who`` was not made after all."""
        with self._lock:
            for key in who:
                times = self._times.get(key)
                if times:
                    times.pop()

    def succeeded(self, who: Sequence[tuple[str, str]]) -> None:
        """The attempt just counted under ``who`` was right."""
        with self._lock:
            for key in who:
                times = self._times.get(key)
                if times is None:
                    continue
                if key[0] in self.afresh:
                    del self._times[key]
                elif times:
                    times.pop()


class _Hashing:
    """Runs the checks of passwords: a few at once, a few waiting, and nobody else. A check
    that waits holds no worker thread: the rest of the server goes on answering."""

    def __init__(self, at_once: int = _HASHING_AT_ONCE, waiting: int = _HASHING_WAITING) -> None:
        self.at_once, self.waiting = at_once, waiting
        self._gates: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, list[Any]] = (
            weakref.WeakKeyDictionary()
        )

    async def run(self, function: Callable[..., _T], *args: Any) -> _T:
        loop = asyncio.get_running_loop()
        gate = self._gates.get(loop)
        if gate is None:
            gate = self._gates[loop] = [asyncio.Semaphore(self.at_once), 0]
        if gate[1] >= self.at_once + self.waiting:
            raise _Busy
        gate[1] += 1
        try:
            async with gate[0]:
                return await run_in_threadpool(function, *args)
        finally:
            gate[1] -= 1


def address_key(host: str) -> str:
    """What attempts from ``host`` are counted under: the address, or for IPv6 its /64 (one
    computer has as many addresses as it likes there)."""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return "unknown"
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return str(address.ipv4_mapped)
        return str(ipaddress.ip_network((int(address) >> 64 << 64, 64)))
    return str(address)


def _json(body: Any, status: int = 200, headers: dict[str, str] | None = None) -> Response:
    return Response(
        json.dumps(body, allow_nan=False, ensure_ascii=False),
        status_code=status,
        media_type="application/json",
        headers={"Cache-Control": "no-store", **(headers or {})},
    )


def _cookie(request: Request, token: str, max_age: int) -> str:
    """The session cookie: never read by a script, never sent by another site. Marked Secure
    only when the connection is: over plain http a browser would not keep it."""
    secure = "; Secure" if request.url.scheme == "https" else ""
    return f"{SESSION_COOKIE}={token}; Path=/; Max-Age={max_age}; HttpOnly; SameSite=Strict{secure}"


def register_session_routes(
    app: FastAPI,
    settings: Settings,
    accounts: AccountStore | None,
    attempts: Attempts | None = None,
    keys: KeyStore | None = None,
) -> None:
    """``accounts`` is None unless ``auth.mode`` is "accounts"."""
    counted = attempts or Attempts()
    hashing = _Hashing()

    def kept() -> AccountStore:
        if accounts is None:
            raise InvalidRequestError("this server keeps no password: who signs in is not its business")
        return accounts

    def counting(who: Sequence[tuple[str, str]]) -> None:
        wait = counted.begin(who)
        if wait > 0:
            log.warning("too many attempts: %s", ", ".join(kind for kind, _ in who))
            raise TooManyAttempts("too many attempts: try again later", wait)

    @app.exception_handler(TooManyAttempts)
    async def _too_many(request: Request, exc: TooManyAttempts) -> Response:
        return _json(
            {"error": {"code": exc.code, "message": exc.public_message}},
            429,
            {"Retry-After": str(max(1, math.ceil(exc.wait_s)))},
        )

    @app.get("/api/session")
    def session_state(request: Request) -> Response:
        """Who is signed in, if anybody: what the page asks before anything else. Open: it
        says nothing to somebody who is not signed in, but whether the very first account is
        still to be made (``setup``)."""
        out: dict[str, Any] = {
            "auth_mode": settings.auth_mode,
            "user": None,
            "temporary": False,
            "setup": False,
        }
        if accounts is None:
            return _json(out)
        token = session_token(request)
        found = accounts.session(token) if token is not None else None
        if found is not None:
            out.update(user=found.name, temporary=found.temporary)
        else:
            out["setup"] = not accounts.accounts()  # an unreadable file is an error, not "none yet"
        return _json(out)

    @app.post("/api/session")
    async def sign_in(request: Request) -> Response:
        """Sign in: ``{"user": …, "password": …}``. The session comes back as a cookie."""
        store = kept()
        body = await json_body(request)
        if set(body) != {"user", "password"}:
            raise InvalidRequestError("expected {user, password}")
        if not isinstance(body["user"], str) or not isinstance(body["password"], str):
            raise InvalidRequestError("a name and a password are text")
        address = address_key(request.client.host if request.client is not None else "")
        name = normal_name(body["user"])
        who = [("address", address)]
        if name is not None:  # what cannot be a name is counted for its address only
            who += [("pair", f"{name} from {address}"), ("name", name)]
        counting(who)
        try:
            token = await hashing.run(store.sign_in, name, body["password"]) if name is not None else None
        except _Busy:
            counted.undo(who)  # not an attempt: nothing was tried
            raise TooManyAttempts("the server is checking many passwords: try again in a moment", 2) from None
        if token is None:
            raise BadCredentials("wrong name or password")
        counted.succeeded(who)
        found = store.session(token)
        log.info("signed in: %s", name)
        return _json(
            {"user": name, "temporary": bool(found and found.temporary)},
            headers={"Set-Cookie": _cookie(request, token, int(SESSION_MAX_S))},
        )

    @app.delete("/api/session")
    async def sign_out(request: Request) -> Response:
        """Sign out: the session ends on the server, whatever the browser keeps."""
        if accounts is not None:
            token = session_token(request)
            if token is not None:
                await run_in_threadpool(accounts.close_session, token)
        return _json({"user": None}, headers={"Set-Cookie": _cookie(request, "", 0)})

    @app.put("/api/me/password")
    async def change_password(request: Request) -> Response:
        """Change one's password: ``{"current": …, "new": …}``. The other sessions of the
        account end, and its personal keys are revoked: whoever knew the old password, or held
        a key made with it, is out."""
        store = kept()
        user = session_user(request, settings, temporary_too=True)
        body = await json_body(request)
        if set(body) != {"current", "new"}:
            raise InvalidRequestError("expected {current, new}")
        current, new = body["current"], body["new"]
        if not isinstance(current, str) or not isinstance(new, str):
            raise InvalidRequestError("passwords are text")
        who = [("change", user.name)]
        counting(who)
        try:
            proof = await hashing.run(store.proof, user.name, current)
        except _Busy:
            counted.undo(who)
            raise TooManyAttempts("the server is checking many passwords: try again in a moment", 2) from None
        if proof is None:
            raise BadCredentials("wrong password")
        counted.succeeded(who)
        store.check(user.name, new)
        if same_password(new, current):  # as passwords are compared: another spelling is the same
            raise InvalidRequestError("the new password is the current one")
        if keys is not None:
            await run_in_threadpool(keys.revoke_all, user.name)
        token = session_token(request)
        changed = await run_in_threadpool(
            lambda: store.set_password(user.name, new, temporary=False, keep=token, expecting=proof)
        )
        if not changed:  # reset or removed by an administrator meanwhile: theirs stands
            raise BadCredentials("wrong password")
        if keys is not None:  # those another session of the account made meanwhile (see admin.py)
            await run_in_threadpool(keys.revoke_all, user.name)
        log.info("account %s: password changed by its owner", user.name)
        return _json({"user": user.name, "temporary": False})
