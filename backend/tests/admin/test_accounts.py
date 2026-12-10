"""The file of the built-in accounts (ADR 017): what it keeps of a password and of a session,
who it lets in, what it never writes over, and the steps that must stay one step."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import threading
import unicodedata
from pathlib import Path
from typing import Any

import pytest

from imagebio.admin import accounts as module
from imagebio.admin.accounts import (
    SESSION_IDLE_S,
    SESSION_MAX_S,
    AccountStore,
    AccountsUnavailableError,
    normal_name,
)
from imagebio.core.errors import InvalidRequestError

PASSWORD = "correct horse battery"
OTHER = "another long password"
CHEAP = {"n": 2**14, "r": 8, "p": 1}
SHIPPED = dict(module._COST)  # before any test lowers it


class Clock:
    def __init__(self) -> None:
        self.now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture(autouse=True)
def cheap(monkeypatch: pytest.MonkeyPatch) -> None:
    """Hash at a low cost: these tests are about what is kept, not about the time it takes."""
    monkeypatch.setattr(module, "_COST", dict(CHEAP))


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def store(tmp_path: Path, clock: Clock) -> AccountStore:
    s = AccountStore(tmp_path, clock)
    s.set_password("alice", PASSWORD, temporary=False)
    return s


def on_disk(store: AccountStore) -> dict[str, Any]:
    return json.loads(store.path.read_text())


def mode(path: Path) -> int:
    return stat.S_IMODE(os.stat(path).st_mode)


# ── what is kept ─────────────────────────────────────────────────────────────
def test_a_password_is_kept_as_the_scrypt_of_it_and_nothing_else(store: AccountStore) -> None:
    data = on_disk(store)
    assert data["schema"] == "imagebio.accounts" and list(data["accounts"]) == ["alice"]
    kept = data["accounts"]["alice"]["scrypt"]
    assert {k: kept[k] for k in "nrp"} == CHEAP and len(bytes.fromhex(kept["salt"])) == 16
    # the reference: hashlib, from what the file says
    expected = hashlib.scrypt(
        PASSWORD.encode(), salt=bytes.fromhex(kept["salt"]), n=kept["n"], r=kept["r"], p=kept["p"],
        maxmem=2**27, dklen=32,
    )  # fmt: skip
    assert kept["hash"] == expected.hex()
    assert PASSWORD not in store.path.read_text()
    assert mode(store.path) == 0o600 and mode(store.path.with_name("accounts.lock")) == 0o600


def test_the_cost_shipped_is_the_one_documented() -> None:
    assert SHIPPED == {"n": 2**15, "r": 8, "p": 3}


def test_two_accounts_with_one_password_do_not_look_alike(store: AccountStore) -> None:
    store.set_password("bob", PASSWORD, temporary=False)
    a, b = (on_disk(store)["accounts"][n]["scrypt"] for n in ("alice", "bob"))
    assert a["salt"] != b["salt"] and a["hash"] != b["hash"]


def test_a_session_is_kept_as_the_sha256_of_its_token(store: AccountStore) -> None:
    token = store.sign_in("alice", PASSWORD)
    assert token is not None and len(token) == 43
    kept = on_disk(store)["accounts"]["alice"]["sessions"]
    assert [s["hash"] for s in kept] == [hashlib.sha256(token.encode()).hexdigest()]
    assert token not in store.path.read_text()


@pytest.mark.parametrize(
    ("typed", "name"),
    [("alice", "alice"), ("  Alice ", "alice"), ("a.b_c-d@lab", "a.b_c-d@lab"), ("x" * 64, "x" * 64)],
)
def test_names(typed: str, name: str) -> None:
    assert normal_name(typed) == name


@pytest.mark.parametrize(
    "typed", ["", " ", "-alice", "al ice", "alice,root", "x" * 65, "é", "a/b", "a\nb", None, 7, ["alice"]]
)
def test_what_is_not_a_name(typed: object) -> None:
    assert normal_name(typed) is None


@pytest.mark.parametrize(
    ("name", "password"),
    [
        ("alice", "short"),
        ("alice", "x" * 257),
        ("alice", "two lines\nof password"),
        ("alice-the-first", "Alice-The-First"),
        ("Alice", PASSWORD),
        ("", PASSWORD),
        ("alice", None),
        ("alice", 12345678901),
    ],
)
def test_what_is_refused_before_anything_is_written(tmp_path: Path, name: Any, password: Any) -> None:
    store = AccountStore(tmp_path)
    with pytest.raises(InvalidRequestError):
        store.set_password(name, password, temporary=False)
    assert not store.path.exists()


def test_one_password_whatever_the_keyboard_composes(store: AccountStore) -> None:
    composed = "mot de passe préféré"
    store.set_password("bob", unicodedata.normalize("NFC", composed), temporary=False)
    assert store.verify("bob", unicodedata.normalize("NFD", composed))


# ── who gets in ──────────────────────────────────────────────────────────────
def test_the_password_and_only_it(store: AccountStore) -> None:
    assert store.verify("alice", PASSWORD)
    for wrong in (OTHER, PASSWORD.upper(), PASSWORD + " ", "", "x" * 300, None, 7):
        assert not store.verify("alice", wrong)
    assert not store.verify("nobody", PASSWORD) and store.sign_in("nobody", PASSWORD) is None


def test_what_cannot_be_a_password_is_never_hashed(store: AccountStore, monkeypatch) -> None:
    hashed: list[str] = []
    real = module._scrypt
    monkeypatch.setattr(module, "_scrypt", lambda p, *a: (hashed.append(p), real(p, *a))[1])
    for impossible in ("short", "x" * 1000, None):
        assert not store.verify("alice", impossible) and not store.verify("nobody", impossible)
    assert hashed == []
    store.verify("nobody", PASSWORD)  # a name without an account costs what an account costs
    assert hashed == [PASSWORD]


def test_sessions_end(store: AccountStore, clock: Clock) -> None:
    token = store.sign_in("alice", PASSWORD)
    found = store.session(token)
    assert found is not None and found.name == "alice" and found.temporary is False
    for nothing in (None, "", "x" * 43, token[:-1], token + "x", 7):
        assert store.session(nothing) is None
    clock.now += SESSION_IDLE_S - 60
    assert store.session(token) is not None  # used: its idle time starts again
    clock.now += SESSION_IDLE_S - 60
    assert store.session(token) is not None
    clock.now += SESSION_IDLE_S + 1
    assert store.session(token) is None  # left alone too long
    token = store.sign_in("alice", PASSWORD)
    for _ in range(8):  # used every twelve days, it still ends after ninety
        clock.now += 12 * 86400
        last = store.session(token)
    assert last is None and clock.now - 1_800_000_000.0 > SESSION_MAX_S


def test_signing_out_and_what_a_new_password_ends(store: AccountStore) -> None:
    here, there, gone = (store.sign_in("alice", PASSWORD) for _ in range(3))
    store.close_session(gone)
    assert store.session(gone) is None and store.session(here) is not None
    assert store.set_password("alice", OTHER, temporary=False, keep=here)
    assert store.session(here) is not None and store.session(there) is None
    assert store.set_password("alice", PASSWORD, temporary=True)
    assert store.session(here) is None
    token = store.sign_in("alice", PASSWORD)
    assert store.session(token).temporary is True
    assert store.accounts() == [
        {"name": "alice", "temporary": True, "changed": 1_800_000_000.0, "sessions": 1}
    ]


def test_no_more_than_twenty_sessions_each_the_oldest_goes(store: AccountStore, clock: Clock) -> None:
    tokens = []
    for _ in range(22):
        clock.now += 1
        tokens.append(store.sign_in("alice", PASSWORD))
    assert [store.session(t) is not None for t in tokens] == [False, False] + [True] * 20


def test_removing_an_account(store: AccountStore) -> None:
    token = store.sign_in("alice", PASSWORD)
    assert store.remove("alice") is True and store.remove("alice") is False
    assert store.session(token) is None and not store.has("alice") and store.accounts() == []
    assert store.open_session("alice") is None


# ── two processes on one state directory ─────────────────────────────────────
def test_what_another_process_did_is_seen_at_once(store: AccountStore, tmp_path: Path, clock: Clock) -> None:
    other = AccountStore(tmp_path, clock)  # the command line, or a second server
    token = store.sign_in("alice", PASSWORD)
    other.set_password("bob", PASSWORD, temporary=False)
    assert store.has("bob") and store.verify("bob", PASSWORD)
    other.set_password("alice", OTHER, temporary=False)
    assert not store.verify("alice", PASSWORD) and store.verify("alice", OTHER)
    module_time = module.time.monotonic()
    store._looked_at = module_time - 2  # the file is looked at again at most every second
    assert store.session(token) is None
    assert set(on_disk(store)["accounts"]) == {"alice", "bob"}  # neither wrote over the other


def test_a_file_that_does_not_read_is_an_error_and_is_never_written_over(
    store: AccountStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = store.sign_in("alice", PASSWORD)
    before = store.path.read_bytes()
    real = Path.read_bytes

    def failing(self: Path) -> bytes:
        if self.name == "accounts.json":
            raise PermissionError(13, "Permission denied")
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", failing)
    store._looked_at = 0.0
    for refused in (
        lambda: store.session(token),
        store.accounts,
        lambda: store.has("alice"),
        lambda: store.verify("alice", PASSWORD),
        lambda: store.set_password("bob", PASSWORD, temporary=False),
        lambda: store.remove("alice"),
        lambda: store.open_session("alice"),
    ):
        with pytest.raises(AccountsUnavailableError):
            refused()
    monkeypatch.setattr(Path, "read_bytes", real)
    assert store.path.read_bytes() == before
    assert store.session(token) is not None and store.accounts()[0]["name"] == "alice"


def test_a_file_that_is_not_a_file_of_accounts_is_set_aside_by_the_next_password_given(
    tmp_path: Path, clock: Clock
) -> None:
    (tmp_path / "accounts.json").write_text('{"schema": "something else"}')
    store = AccountStore(tmp_path, clock)
    store.set_password("alice", PASSWORD, temporary=False)
    aside = [p.name for p in tmp_path.iterdir() if p.name.startswith("accounts.json.unusable-")]
    assert len(aside) == 1 and (tmp_path / aside[0]).read_text() == '{"schema": "something else"}'
    assert store.verify("alice", PASSWORD) and [a["name"] for a in store.accounts()] == ["alice"]


def test_an_entry_that_is_not_an_account_is_left_out(tmp_path: Path, store: AccountStore) -> None:
    data = on_disk(store)
    good = data["accounts"]["alice"]
    data["accounts"] |= {
        "Bob": good,
        "carol": {**good, "scrypt": {**good["scrypt"], "n": "many"}},
        "dave": {**good, "sessions": [{"hash": "zz"}]},
        "erin": "a password in clear",
    }
    store.path.write_text(json.dumps(data))
    assert [a["name"] for a in AccountStore(tmp_path).accounts()] == ["alice"]


def test_a_cost_the_file_asks_for_is_bounded(tmp_path: Path, store: AccountStore) -> None:
    data = on_disk(store)
    data["accounts"]["alice"]["scrypt"]["n"] = 2**24  # 16 GiB if it were obeyed
    store.path.write_text(json.dumps(data))
    assert AccountStore(tmp_path).verify("alice", PASSWORD) is False


def test_a_lock_file_made_readable_by_all_is_put_right(tmp_path: Path) -> None:
    lock = tmp_path / "accounts.lock"
    lock.write_text("")
    lock.chmod(0o644)  # who can read a lock file can hold it and keep everybody waiting
    AccountStore(tmp_path).set_password("alice", PASSWORD, temporary=False)
    assert mode(lock) == 0o600


# ── a password verified, then something done: one step ───────────────────────
def test_a_password_hashed_at_another_cost_is_hashed_again_at_todays(
    store: AccountStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = store.sign_in("alice", PASSWORD)
    old = on_disk(store)["accounts"]["alice"]["scrypt"]
    monkeypatch.setattr(module, "_COST", {"n": 2**13, "r": 8, "p": 2})
    proof = store.proof("alice", PASSWORD)
    new = on_disk(store)["accounts"]["alice"]["scrypt"]
    assert {k: new[k] for k in "nrp"} == {"n": 2**13, "r": 8, "p": 2} and new["hash"] != old["hash"]
    assert proof == new["hash"] and store.verify("alice", PASSWORD)
    assert store.session(token) is not None  # nobody is signed out for it
    assert not store.verify("alice", OTHER)


def test_a_change_only_stands_on_the_password_that_was_verified(store: AccountStore) -> None:
    proof = store.proof("alice", PASSWORD)
    assert proof is not None
    # meanwhile an administrator gives the account another password
    store.set_password("alice", "given by an administrator", temporary=True)
    assert store.set_password("alice", OTHER, temporary=False, expecting=proof) is False
    assert store.open_session("alice", expecting=proof) is None
    assert store.verify("alice", "given by an administrator") and not store.verify("alice", OTHER)
    assert store.accounts()[0]["temporary"] is True
    # ... or removes it: the change does not bring it back
    proof = store.proof("alice", "given by an administrator")
    store.remove("alice")
    assert store.set_password("alice", OTHER, temporary=False, expecting=proof) is False
    assert store.open_session("alice", expecting=proof) is None and not store.has("alice")


def test_a_reset_that_lands_while_a_password_is_checked_wins(
    store: AccountStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The check is slow (a hash); the reset arrives in the middle of it."""
    real = module._scrypt
    state = {"armed": True}

    def slow(password: str, *rest: Any) -> bytes:
        out = real(password, *rest)
        if state["armed"] and password == PASSWORD:
            state["armed"] = False
            done = threading.Thread(
                target=lambda: store.set_password("alice", "given by an administrator", temporary=True)
            )
            done.start()
            done.join()
        return out

    monkeypatch.setattr(module, "_scrypt", slow)
    assert store.sign_in("alice", PASSWORD) is None  # the old password no longer opens a session
    assert on_disk(store)["accounts"]["alice"]["sessions"] == []


def test_a_rehash_does_not_undo_a_password_changed_meanwhile(
    store: AccountStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_record = AccountStore._record
    monkeypatch.setattr(module, "_COST", {"n": 2**13, "r": 8, "p": 1})  # alice's hash is now "older"
    state = {"armed": True}

    def record(self: AccountStore, password: str, temporary: bool) -> dict[str, Any]:
        out = real_record(self, password, temporary)
        if state["armed"]:  # the rehash is being prepared: the password changes under it
            state["armed"] = False
            self.set_password("alice", OTHER, temporary=False)
        return out

    monkeypatch.setattr(AccountStore, "_record", record)
    assert store.proof("alice", PASSWORD) is None
    assert store.verify("alice", OTHER) and not store.verify("alice", PASSWORD)


# ── what a second, independent review found (of the code as rewritten) ───────
TOKEN = "t" * 43  # the form of a session, and nobody's


def test_a_file_that_is_not_a_file_of_accounts_is_not_an_empty_one(
    tmp_path: Path, store: AccountStore
) -> None:
    """A truncated or mangled file used to read as "no account yet": the page then offered the
    first-start instructions, and the first sign-out of a stranger replaced the file."""
    token = store.sign_in("alice", PASSWORD)
    for damaged in (b"", b'{"schema": "imagebio.accou', b'{"schema": "something else"}', b"[]"):
        store.path.write_bytes(damaged)
        for fresh in (store, AccountStore(tmp_path)):
            for refused in (
                fresh.accounts,
                lambda fresh=fresh: fresh.has("alice"),
                lambda fresh=fresh: fresh.password_id("alice"),
                lambda fresh=fresh: fresh.verify("alice", PASSWORD),
                lambda fresh=fresh: fresh.open_session("alice"),
                lambda fresh=fresh: fresh.remove("alice"),
                lambda fresh=fresh: fresh.close_session(token),
                lambda fresh=fresh: fresh.close_session(TOKEN),
                lambda fresh=fresh: fresh.set_password("alice", OTHER, temporary=False, expecting="0" * 64),
            ):
                with pytest.raises(AccountsUnavailableError):
                    refused()
        store._looked_at = 0.0
        with pytest.raises(AccountsUnavailableError):
            store.session(token)
        assert store.path.read_bytes() == damaged
        assert not [p for p in tmp_path.iterdir() if ".unusable-" in p.name]


def test_entries_that_are_no_accounts_stay_in_the_file(tmp_path: Path, store: AccountStore) -> None:
    """They were left out when reading, then gone for good at the next write: a line somebody
    mistyped by hand took the account with it at the next sign-in of anybody."""
    data = on_disk(store)
    good = data["accounts"]["alice"]
    mistyped = {**good, "scrypt": {**good["scrypt"], "n": "many"}}
    data["accounts"] |= {"carol": mistyped, "erin": "a password in clear"}
    store.path.write_text(json.dumps(data))
    other = AccountStore(tmp_path)
    assert other.sign_in("alice", PASSWORD) is not None  # a write
    other.set_password("bob", PASSWORD, temporary=False)  # another
    kept = on_disk(other)["accounts"]
    assert kept["carol"] == mistyped and kept["erin"] == "a password in clear" and "bob" in kept
    assert [a["name"] for a in other.accounts()] == ["alice", "bob"]
    # given a password, or removed, the entry is an account again or is gone
    other.set_password("carol", PASSWORD, temporary=False)
    assert other.remove("erin") is True and other.remove("erin") is False
    assert sorted(on_disk(other)["accounts"]) == ["alice", "bob", "carol"]
    assert other.verify("carol", PASSWORD)


@pytest.mark.parametrize("failing", ["fsync", "replace"])
def test_what_could_not_be_written_is_not_believed(
    tmp_path: Path, store: AccountStore, monkeypatch: pytest.MonkeyPatch, failing: str
) -> None:
    """A write that failed (disk full) left the change in memory: a session closed here and
    open for every other process, a password changed here only, until the next write."""
    token = store.sign_in("alice", PASSWORD)
    before = store.path.read_bytes()

    def full(*args: object, **kwargs: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, failing, full)
    for change in (
        lambda: store.close_session(token),
        lambda: store.set_password("alice", OTHER, temporary=False),
        lambda: store.remove("alice"),
        lambda: store.open_session("alice"),
    ):
        with pytest.raises(OSError, match="No space left"):
            change()
    monkeypatch.undo()
    monkeypatch.setattr(module, "_COST", dict(CHEAP))
    assert store.path.read_bytes() == before
    assert store.session(token) is not None and AccountStore(tmp_path).session(token) is not None
    assert store.verify("alice", PASSWORD) and not store.verify("alice", OTHER)
    assert store.accounts()[0]["sessions"] == 1


def test_nothing_is_written_for_somebody_who_was_not_signed_in(store: AccountStore, clock: Clock) -> None:
    """Signing out without a session rewrote the file and waited for the disk each time:
    anybody could keep the server writing."""
    token = store.sign_in("alice", PASSWORD)
    clock.now += 5
    assert store.session(token) is not None  # a use not written yet
    before = (store.path.stat().st_ino, store.path.stat().st_mtime_ns, store.path.read_bytes())
    for _ in range(3):
        store.close_session(TOKEN)
        store.close_session("not even the form of one")
    assert (store.path.stat().st_ino, store.path.stat().st_mtime_ns, store.path.read_bytes()) == before
    store.close_session(token)  # somebody's: written
    assert store.path.read_bytes() != before and store.session(token) is None


@pytest.mark.parametrize(
    "cost",
    [
        {"p": 10**6},  # hours of one processor for each attempt, within the memory allowed
        {"p": 0},
        {"r": 0},
        {"r": 2**20},
        {"n": 2**21},
        {"n": 2**14 + 1},  # scrypt wants a power of two
        {"n": 2},
        {"n": True},
        {"p": 1.0},
    ],
)
def test_a_cost_this_program_would_never_write_is_no_account(
    tmp_path: Path, store: AccountStore, cost: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only the memory was bounded: the file could name a cost that keeps a processor busy for
    hours at each attempt on that name (two of them stop every sign-in)."""
    data = on_disk(store)
    data["accounts"]["alice"]["scrypt"] |= cost
    store.path.write_text(json.dumps(data))
    monkeypatch.setattr(module, "_scrypt", lambda *a, **k: pytest.fail("hashed at a cost of the file"))
    assert AccountStore(tmp_path).accounts() == []


def test_two_sign_ins_at_an_older_cost_both_get_in(
    store: AccountStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both verify the password against the old hash; the first to hash it again at today's
    cost made the other one fail, with the right password."""
    monkeypatch.setattr(module, "_COST", {"n": 2**13, "r": 8, "p": 2})
    real, inner = store._record, []

    def record_while_another_signs_in(password: str, temporary: bool) -> dict[str, Any]:
        if not inner:
            inner.append(None)
            inner[0] = store.sign_in("alice", PASSWORD)  # the whole of another sign-in, in between
        return real(password, temporary)

    monkeypatch.setattr(store, "_record", record_while_another_signs_in)
    token = store.sign_in("alice", PASSWORD)
    assert token is not None and inner[0] is not None
    assert store.session(token) is not None and store.session(inner[0]) is not None
    assert {k: on_disk(store)["accounts"]["alice"]["scrypt"][k] for k in "nrp"} == {
        "n": 2**13,
        "r": 8,
        "p": 2,
    }
    assert store.sign_in("alice", OTHER) is None


def test_two_spellings_of_one_password_are_one_password() -> None:
    assert module.same_password("ﬁne and long enough", "fine and long enough")  # the ligature fi
    assert module.same_password("cafe\u0301 au lait", "caf\u00e9 au lait")
    assert not module.same_password("Fine and long enough", "fine and long enough")


def test_every_password_given_has_another_identity(
    store: AccountStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What a personal key is tied to: it changes whenever a password is given, also the same
    one again, and only then."""
    first = store.password_id("alice")
    token = store.sign_in("alice", PASSWORD)
    assert first and len(first) == 16 and store.session(token).password_id == first  # type: ignore[union-attr]
    assert store.password_id("nobody") is None
    monkeypatch.setattr(module, "_COST", {"n": 2**13, "r": 8, "p": 2})
    assert store.sign_in("alice", PASSWORD) is not None  # hashed again at today's cost: the same password
    assert store.password_id("alice") == first
    store.set_password("alice", PASSWORD, temporary=False, keep=token)
    second = store.password_id("alice")
    assert second and second != first and store.session(token).password_id == second  # type: ignore[union-attr]
    store.set_password("alice", OTHER, temporary=True)
    assert store.password_id("alice") not in (first, second)
    assert first not in store.path.read_text() and second not in store.path.read_text()
