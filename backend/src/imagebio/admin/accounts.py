"""Built-in accounts (ADR 017): names, passwords and sessions kept by imageBio itself, for a
server that people reach directly, without a reverse proxy in front (``auth.mode = "accounts"``).

``<state>/accounts.json`` (written whole, mode 0600) holds, for each account, its password
hashed with scrypt and its open sessions. A session is a random token given to the browser in
a cookie; only its SHA-256 is kept. Nothing here can give a password or a session back.

Accounts are not in the backups, like the personal keys: a backup restored must not bring back
a password changed since, nor a session closed since.

Two steps that must not be told apart by anybody else are one step here: a password is
verified, then something is done because it was right. What was verified (the hash in force,
the "proof") is checked again under the lock when the thing is done, so that a change made in
between (a reset by an administrator, a removal) is never undone by it.
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import threading
import time
import unicodedata
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from imagebio.admin.locks import held
from imagebio.core.config import ACCOUNT_NAME_RE
from imagebio.core.errors import ImageBioError, InvalidRequestError

__all__ = [
    "FILE_NAME",
    "MAX_PASSWORD",
    "MIN_PASSWORD",
    "SESSION_IDLE_S",
    "SESSION_MAX_S",
    "AccountStore",
    "AccountsUnavailableError",
    "Session",
    "normal_name",
    "same_password",
]

log = logging.getLogger("imagebio.accounts")

FILE_NAME: Final = "accounts.json"
LOCK_NAME: Final = "accounts.lock"
SCHEMA: Final = "imagebio.accounts"
NAME_RE: Final = ACCOUNT_NAME_RE
MIN_PASSWORD: Final = 10
MAX_PASSWORD: Final = 256
#: A session ends when it was not used for this long, and whatever happens after that long.
SESSION_IDLE_S: Final = 14 * 86400.0
SESSION_MAX_S: Final = 90 * 86400.0
_MAX_SESSIONS: Final = 20  # per account: the oldest goes
_MAX_ACCOUNTS: Final = 5000
#: scrypt: 32 MiB and about a tenth of a second for each password tried. Kept with each hash,
#: so that it can be raised: a password is hashed again at today's cost when it is next given.
_COST: dict[str, int] = {"n": 2**15, "r": 8, "p": 3}
_MAX_MEMORY: Final = 2**28  # what a hash read from the file may ask for, whatever it says
#: The costs a file may name: scrypt takes time in proportion to n * r * p, and memory bounds
#: only n * r. A cost outside these is not an account of this program.
_COST_RANGE: Final = {"n": (2**10, 2**20), "r": (1, 32), "p": (1, 16)}
_SALT_BYTES: Final = 16
_HASH_BYTES: Final = 32
_TOKEN: Final = re.compile(r"[A-Za-z0-9_-]{43}")  # secrets.token_urlsafe(32)
_NO_SALT: Final = bytes(_SALT_BYTES)
_SEEN_WRITE_S: Final = 600.0  # "last used" reaches the file at most this often
_LOOK_EVERY_S: Final = 1.0  # how often the file is looked at for a change made by another process
#: Hashes at once in this process: each takes 32 MiB and a processor.
_hashing = threading.BoundedSemaphore(2)


class AccountsUnavailableError(ImageBioError):
    """The file of the accounts is there but could not be read just now: nobody is told they
    are signed out, and nothing is written over it."""

    status = 503
    code = "accounts_unavailable"


@dataclass(frozen=True, slots=True)
class Session:
    name: str
    #: The password was given by an administrator: only choosing one's own is allowed.
    temporary: bool
    #: Which password of the account this session was opened under (it changes with every
    #: password given): what a personal key made in this session is tied to.
    password_id: str = ""


def normal_name(name: object) -> str | None:
    """``name`` as accounts are named (spaces around and capitals do not count), or None when
    it cannot be the name of an account."""
    if not isinstance(name, str) or len(name) > 256:
        return None
    lowered = name.strip().lower()
    return lowered if NAME_RE.fullmatch(lowered) else None


def _as_typed(password: str) -> str:
    """One spelling for what two keyboards send for the same characters."""
    return unicodedata.normalize("NFKC", password)


def same_password(one: str, other: str) -> bool:
    """Whether two texts are the same password, as passwords are compared here."""
    return _as_typed(one) == _as_typed(other)


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("ascii", "replace")).hexdigest()


def _scrypt(password: str, salt: bytes, cost: Mapping[str, Any]) -> bytes:
    with _hashing:
        return hashlib.scrypt(
            _as_typed(password).encode("utf-8"),
            salt=salt,
            n=int(cost["n"]),
            r=int(cost["r"]),
            p=int(cost["p"]),
            maxmem=_MAX_MEMORY,
            dklen=_HASH_BYTES,
        )


def _hex(value: object, length: int) -> bool:
    return isinstance(value, str) and re.fullmatch(rf"[0-9a-f]{{{2 * length}}}", value) is not None


def _number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _payable(cost: Mapping[str, Any]) -> bool:
    """Whether a cost read from the file is one this program may be asked to pay."""
    for key, (low, high) in _COST_RANGE.items():
        value = cost.get(key)
        if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
            return False
    return bool(cost["n"] & (cost["n"] - 1) == 0)  # scrypt wants a power of two


def _usable(name: object, account: object) -> bool:
    """Whether an entry of the file is an account as this program writes them."""
    if not isinstance(name, str) or normal_name(name) != name or not isinstance(account, dict):
        return False
    scrypt, sessions = account.get("scrypt"), account.get("sessions", [])
    return (
        isinstance(scrypt, dict)
        and _payable(scrypt)
        and isinstance(account.get("id", ""), str)
        and _hex(scrypt.get("salt"), _SALT_BYTES)
        and _hex(scrypt.get("hash"), _HASH_BYTES)
        and isinstance(account.get("temporary", False), bool)
        and isinstance(sessions, list)
        and all(
            isinstance(s, dict)
            and _hex(s.get("hash"), 32)
            and _number(s.get("created"))
            and _number(s.get("seen"))
            for s in sessions
        )
    )


class AccountStore:
    def __init__(self, directory: Path, clock: Callable[[], float] = time.time) -> None:
        self.path = directory / FILE_NAME
        self._clock = clock
        self._lock = threading.RLock()
        self._accounts: dict[str, dict[str, Any]] = {}
        self._sessions: dict[str, str] = {}  # digest of a session -> the name of its account
        self._raw: bytes | None = None  # the content of the file last read or written
        self._unread = True  # the file is there but its last read failed: never written over
        self._damaged = False  # the file reads but is not a file of accounts: set aside before writing
        self._left_out: dict[str, Any] = {}  # entries of the file that are no accounts: kept as they are
        self._stale = False  # a write failed: memory is not the file, read it again
        self._looked_at = 0.0
        self._seen: dict[str, float] = {}  # digest -> last use not yet written
        self._written_at = 0.0
        with self._lock:
            self._fresh()

    # ── the file ─────────────────────────────────────────────────────────────
    def _fresh(self) -> None:
        """Take what another process wrote (the lock is held): the command line that makes an
        account, another server on the same state directory. The file is small and read whole;
        its content tells a change. A read that fails is tried again at the next look, and
        nothing is written over the file meanwhile."""
        try:
            raw: bytes | None = self.path.read_bytes()
        except FileNotFoundError:
            raw = None
        except OSError:
            self._unread = True
            return
        if raw == self._raw and not self._unread and not self._stale:
            return
        self._raw, self._unread, self._damaged, self._accounts = raw, False, False, {}
        self._left_out, self._stale = {}, False
        if raw is not None:
            try:
                data = json.loads(raw.decode("utf-8"))
            except ValueError:
                data = None
            accounts = (
                data.get("accounts") if isinstance(data, dict) and data.get("schema") == SCHEMA else None
            )
            if isinstance(accounts, dict):
                self._accounts = {n: a for n, a in accounts.items() if _usable(n, a)}
                # kept, and written back as they are: a line somebody mistyped is theirs to mend
                self._left_out = {n: a for n, a in accounts.items() if n not in self._accounts}
                for name in sorted(self._left_out)[:10]:
                    log.error("an entry of the accounts file is not an account and is left out: %.64r", name)
            else:
                self._damaged = True
                log.error(
                    "the accounts file is not a file of accounts: nobody can sign in; the next "
                    "'imagebio account set' sets it aside and starts another"
                )
        self._index()

    def _index(self) -> None:
        self._sessions = {s["hash"]: n for n, a in self._accounts.items() for s in a.get("sessions", [])}

    def _save(self) -> None:
        for account in self._accounts.values():
            for s in account.get("sessions", []):
                s["seen"] = max(s["seen"], self._seen.get(s["hash"], 0.0))
        kept = {n: a for n, a in self._left_out.items() if n not in self._accounts}
        raw = (
            json.dumps({"schema": SCHEMA, "accounts": {**kept, **self._accounts}}, indent=2, sort_keys=True)
            + "\n"
        ).encode()
        if raw == self._raw and not self._damaged:
            # nothing changed (somebody signing out who was not signed in, a refusal): nothing
            # is written, whoever asks and however often
            self._seen.clear()
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self._damaged and self.path.exists():  # kept for whoever wants to see what it was
            stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime(self._clock()))
            os.replace(self.path, self.path.with_name(f"{FILE_NAME}.unusable-{stamp}"))
        staging = self.path.with_name(f".{FILE_NAME}.part")
        fd = os.open(staging, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        os.replace(staging, self.path)
        self._raw, self._left_out, self._damaged = raw, kept, False
        self._seen.clear()
        self._written_at = self._clock()
        self._index()

    @contextlib.contextmanager
    def _writing(self, *, mending: bool = False) -> Iterator[None]:
        """Read, change, write, with no other thread nor process in between. A file that is
        not a file of accounts is only written over (after being set aside) by what gives a
        password (``mending``): nothing a visitor can ask for replaces it."""
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with held(self.path.with_name(LOCK_NAME)):
                self._fresh()
                self._usable_now(mending=mending)
                try:
                    yield
                    self._save()
                except BaseException:
                    # what was changed in memory did not reach the file: memory is the file
                    # again, or a sign-out or a password that failed would hold until the
                    # next change, then come undone
                    self._stale = True
                    with contextlib.suppress(OSError):
                        self._fresh()
                    raise

    def _usable_now(self, *, mending: bool = False) -> None:
        """Refuse to answer from a file that did not read, or that is not a file of accounts:
        neither is "no account" (the lock is held)."""
        if self._unread:
            raise AccountsUnavailableError("the accounts cannot be read just now: try again in a moment")
        if self._damaged and not mending:
            raise AccountsUnavailableError(
                "the accounts file cannot be used: an account given on the command line starts another"
            )

    def _reading(self) -> None:
        """What is in the file now, or an error: never an empty list for a file that did not
        read (the lock is held)."""
        self._fresh()
        self._usable_now()

    def _alive(self, s: Mapping[str, Any], now: float) -> bool:
        seen = max(float(s["seen"]), self._seen.get(s["hash"], 0.0))
        return now - float(s["created"]) < SESSION_MAX_S and now - seen < SESSION_IDLE_S

    def _in_force(self, name: str, proof: str) -> bool:
        record = self._accounts.get(name)
        return record is not None and hmac.compare_digest(str(record["scrypt"]["hash"]), proof)

    # ── accounts ─────────────────────────────────────────────────────────────
    @staticmethod
    def check(name: object, password: object) -> None:
        """Refuse what cannot be the name of an account or its password, before anything is
        revoked, hashed or written for it."""
        if not isinstance(name, str) or normal_name(name) != name:
            raise InvalidRequestError(
                "a name has 1 to 64 lower-case letters, digits, '.', '_', '-' or '@', and starts "
                "with a letter or a digit"
            )
        if not isinstance(password, str) or not MIN_PASSWORD <= len(_as_typed(password)) <= MAX_PASSWORD:
            raise InvalidRequestError(f"a password has {MIN_PASSWORD} to {MAX_PASSWORD} characters")
        if any(unicodedata.category(ch) in ("Cc", "Cs", "Zl", "Zp") for ch in password):
            raise InvalidRequestError("a password is one line of text")
        if _as_typed(password).lower() == name:
            raise InvalidRequestError("a password is not the name")

    def _record(self, password: str, temporary: bool) -> dict[str, Any]:
        salt = secrets.token_bytes(_SALT_BYTES)
        return {
            # another one with every password given: what a personal key is tied to
            "id": secrets.token_hex(8),
            "scrypt": {**_COST, "salt": salt.hex(), "hash": _scrypt(password, salt, _COST).hex()},
            "temporary": temporary,
            "changed": self._clock(),
            "sessions": [],
        }

    def set_password(
        self,
        name: str,
        password: str,
        *,
        temporary: bool,
        keep: str | None = None,
        expecting: str | None = None,
    ) -> bool:
        """Give ``name`` this password, making the account when there is none. Its sessions
        end, but the one of the token ``keep``. With ``expecting`` (what :meth:`proof` gave),
        only if that password is still the one in force: False otherwise, and nothing changed."""
        self.check(name, password)
        record = self._record(password, temporary)  # the slow part, outside the lock
        kept = _digest(keep) if keep is not None else None
        # a password given with nothing to check it against (the command line, an administrator)
        # is what starts a file anew; one that depends on the current password cannot
        with self._writing(mending=expecting is None):
            if expecting is not None and not self._in_force(name, expecting):
                return False
            old = self._accounts.get(name)
            if old is None and len(self._accounts) >= _MAX_ACCOUNTS:
                raise InvalidRequestError(f"no more than {_MAX_ACCOUNTS} accounts")
            sessions = old.get("sessions", []) if old is not None else []
            record["sessions"] = [s for s in sessions if s["hash"] == kept]
            self._accounts[name] = record
        return True

    def remove(self, name: str) -> bool:
        """Remove the account and its sessions. False when there was none."""
        with self._writing():
            left_out = self._left_out.pop(name, None) is not None  # what was no account goes too
            return self._accounts.pop(name, None) is not None or left_out

    def password_id(self, name: str) -> str | None:
        """Which password ``name`` has now (see :class:`Session`); None without an account."""
        with self._lock:
            self._reading()
            record = self._accounts.get(name)
            return str(record.get("id", "")) if record is not None else None

    def accounts(self) -> list[dict[str, Any]]:
        """The accounts: name, whether the password is a temporary one, when it was last
        changed, how many sessions are open."""
        now = self._clock()
        with self._lock:
            self._reading()
            return [
                {
                    "name": name,
                    "temporary": bool(a.get("temporary", False)),
                    "changed": a.get("changed"),
                    "sessions": sum(1 for s in a.get("sessions", []) if self._alive(s, now)),
                }
                for name, a in sorted(self._accounts.items())
            ]

    def has(self, name: str) -> bool:
        with self._lock:
            self._reading()
            return name in self._accounts

    # ── passwords ────────────────────────────────────────────────────────────
    def proof(self, name: str, password: object, *, _again: bool = True) -> str | None:
        """What shows ``password`` is the password of ``name`` now (the hash it matched), or
        None. A name without an account takes the time an account takes; what cannot be a
        password is never hashed."""
        with self._lock:
            self._reading()
            record = copy.deepcopy(self._accounts.get(name))
        if not isinstance(password, str) or not MIN_PASSWORD <= len(_as_typed(password)) <= MAX_PASSWORD:
            return None
        if record is None:
            _scrypt(password, _NO_SALT, _COST)
            return None
        cost = record["scrypt"]
        try:
            given = _scrypt(password, bytes.fromhex(cost["salt"]), cost)
        except ValueError:  # a cost this computer cannot or may not pay: no telling
            log.error("the password of an account is kept at a cost that cannot be paid here")
            return None
        if not hmac.compare_digest(given, bytes.fromhex(cost["hash"])):
            return None
        if {k: cost[k] for k in "nrp"} == _COST:
            return str(cost["hash"])
        # hashed at another cost: once more at today's, unless it was changed meanwhile
        again = self._record(password, False)["scrypt"]
        with self._writing():
            if self._in_force(name, cost["hash"]):
                self._accounts[name]["scrypt"] = again
                return str(again["hash"])
        # changed meanwhile: by another sign-in that hashed it again (the password is still
        # right, and is checked once more against what is there now), or for another password
        return self.proof(name, password, _again=False) if _again else None

    def verify(self, name: str, password: object) -> bool:
        return self.proof(name, password) is not None

    # ── sessions ─────────────────────────────────────────────────────────────
    def sign_in(self, name: str, password: object) -> str | None:
        """A new session of ``name`` when ``password`` is its password, as one step: None when
        it is not, or is no longer by the time the session would open."""
        proof = self.proof(name, password)
        return self.open_session(name, expecting=proof) if proof is not None else None

    def open_session(self, name: str, *, expecting: str | None = None) -> str | None:
        """The token of a new session of ``name``; None when the account is gone, or when the
        password that was verified (``expecting``) is no longer the one in force."""
        token = secrets.token_urlsafe(32)
        now = self._clock()
        with self._writing():
            record = self._accounts.get(name)
            if record is None or (expecting is not None and not self._in_force(name, expecting)):
                return None
            alive = [s for s in record.get("sessions", []) if self._alive(s, now)]
            alive.append({"hash": _digest(token), "created": now, "seen": now})
            record["sessions"] = alive[-_MAX_SESSIONS:]
        return token

    def session(self, token: object) -> Session | None:
        """Whose session ``token`` is, when it is one that is still open."""
        if not isinstance(token, str) or not _TOKEN.fullmatch(token):
            return None
        digest = _digest(token)
        now = self._clock()
        with self._lock:
            if time.monotonic() - self._looked_at >= _LOOK_EVERY_S or self._unread:
                self._looked_at = time.monotonic()
                self._fresh()  # a session closed by another process ends at once
            self._usable_now()
            found = self._open(digest, now)
            if found is None:
                return None
            self._seen[digest] = now
            if now - self._written_at >= _SEEN_WRITE_S:
                self._written_at = now  # one try per period, whatever happens
                # a full disk does not end a session; a file that does not read is not written over
                with contextlib.suppress(OSError, AccountsUnavailableError), self._writing():
                    pass
                found = self._open(digest, now)  # closed by another process meanwhile?
            return found

    def _open(self, digest: str, now: float) -> Session | None:
        """The open session of this digest, as the accounts are now (the lock is held)."""
        name = self._sessions.get(digest)
        record = self._accounts.get(name) if name is not None else None
        if name is None or record is None:
            return None
        mine = [s for s in record.get("sessions", []) if s["hash"] == digest]
        if not mine or not self._alive(mine[0], now):
            return None
        return Session(name, bool(record.get("temporary", False)), str(record.get("id", "")))

    def close_session(self, token: object) -> None:
        if not isinstance(token, str) or not _TOKEN.fullmatch(token):
            return
        digest = _digest(token)
        with self._lock:
            self._reading()
            if digest not in self._sessions:
                return  # nobody's session: nothing to close, and nothing written for a stranger
        with self._writing():
            for account in self._accounts.values():
                account["sessions"] = [s for s in account.get("sessions", []) if s["hash"] != digest]
