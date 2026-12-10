"""Built-in accounts through the API (ADR 017): nobody enters without signing in, what a
sign-in gives and what ends it, attempts counted, temporary passwords, what administrators do
to accounts, and personal keys beside sessions.

The section at the end holds what an independent review of the first writing found: one test
per defect."""

from __future__ import annotations

import asyncio
import json
import logging
import socket
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from fixtures.api import Tree, build_tree, make_client
from imagebio.admin import accounts as accounts_module
from imagebio.admin.accounts import AccountStore
from imagebio.api.session import Attempts, address_key

PASSWORD = "correct horse battery"
OTHER = "another long password"
GIVEN = "given by an administrator"
LONG = "x" * 1100  # counted as an attempt, never hashed: too long to be a password
JSON = {"Content-Type": "application/json"}


@pytest.fixture(autouse=True)
def cheap(monkeypatch: pytest.MonkeyPatch) -> None:
    """Hash at a low cost: these tests are about who gets in, not about the time it takes."""
    monkeypatch.setattr(accounts_module, "_COST", {"n": 2**14, "r": 8, "p": 1})


@pytest.fixture
def tree(tmp_path: Path) -> Tree:
    return build_tree(tmp_path / "data")


@pytest.fixture
def client(tree: Tree, tmp_path: Path):
    """Nobody signed in. Accounts: root (administrator by the file), alice (group cryoem), bob."""
    with make_client(
        tree, auth_mode="accounts", state_dir=tmp_path / "state", admins=frozenset({"root"})
    ) as c:
        for name in ("root", "alice", "bob"):
            c.app.state.accounts.set_password(name, PASSWORD, temporary=False)
        store = c.app.state.store
        store.set_account("alice", ["cryoem"], False, by="root", version=store.version)
        yield c


def browser(client: TestClient, scheme: str = "http", address: str = "testclient") -> TestClient:
    """Another browser on the same server: its own cookies, and its own address."""
    return TestClient(
        client.app,
        base_url=f"{scheme}://localhost",
        raise_server_exceptions=False,
        client=(address, 50000),
    )


def send(c: TestClient, method: str, url: str, body: Any = None, **headers: str) -> Any:
    content = json.dumps(body) if body is not None else None
    return c.request(method, url, content=content, headers={**(JSON if body is not None else {}), **headers})


def sign_in(c: TestClient, user: str, password: str = PASSWORD, **headers: str) -> Any:
    return send(c, "POST", "/api/session", {"user": user, "password": password}, **headers)


def signed_in(client: TestClient, user: str, password: str = PASSWORD) -> TestClient:
    c = browser(client)
    r = sign_in(c, user, password)
    assert r.status_code == 200, r.text
    return c


def cookie_of(response: Any) -> dict[str, str]:
    """The attributes of the session cookie an answer sets."""
    parts = [p.strip() for p in response.headers["set-cookie"].split(";")]
    name, _, value = parts[0].partition("=")
    assert name == "imagebio_session"
    return {"value": value, **{p.partition("=")[0].lower(): p.partition("=")[2] for p in parts[1:]}}


def code(response: Any) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


def make_key(c: TestClient) -> str:
    made = send(c, "POST", "/api/me/keys", {"name": "script", "days": 7})
    assert made.status_code == 201, made.text
    return made.json()["key"]


def with_key(client: TestClient, key: str, url: str = "/api/me", **headers: str) -> Any:
    return browser(client).get(url, headers={"Authorization": f"Bearer {key}", **headers})


# ── nobody enters without signing in ─────────────────────────────────────────
def test_nothing_is_served_without_a_session_but_the_page(client: TestClient) -> None:
    for url in (
        "/api/me",
        "/api/fs/roots",
        "/api/fs/list?path=public",
        "/api/datasets/info?path=public/gray16.tif",
        "/api/datasets/plane?path=public/gray16.tif",
        "/api/datasets/thumb?path=public/gray16.tif",
        "/api/live/watches",
        "/api/admin/settings",
        "/api/admin/log",
        "/api/me/keys",
        "/api/openapi.json",
        "/api/ai/imagebio_ai.py",
    ):
        assert code(client.get(url)) == (401, "sign_in_required"), url
    for method, url in (
        ("POST", "/api/live/watches?path=public"),
        ("PUT", "/api/admin/passwords"),
        ("DELETE", "/api/admin/passwords?name=alice"),
        ("PUT", "/api/me/password"),
        ("POST", "/api/me/keys"),
    ):
        assert code(send(client, method, url, {})) == (401, "sign_in_required"), url
    assert client.get("/healthz").status_code == 200
    state = client.get("/api/session")
    assert state.status_code == 200 and state.headers["cache-control"] == "no-store"
    assert state.json() == {"auth_mode": "accounts", "user": None, "temporary": False, "setup": False}


def test_signing_in_gives_a_session_in_a_cookie_no_script_reads(client: TestClient) -> None:
    c = browser(client)
    r = sign_in(c, "alice")
    assert r.status_code == 200 and r.json() == {"user": "alice", "temporary": False}
    assert r.headers["cache-control"] == "no-store" and PASSWORD not in r.text
    cookie = cookie_of(r)
    assert len(cookie["value"]) == 43 and cookie["path"] == "/" and cookie["samesite"] == "Strict"
    assert "httponly" in cookie and "secure" not in cookie and "domain" not in cookie
    assert int(cookie["max-age"]) == 90 * 86400
    me = c.get("/api/me").json()
    assert (me["user"], me["groups"], me["admin"], me["auth_mode"]) == (
        "alice",
        ["cryoem"],
        False,
        "accounts",
    )
    assert {r["name"] for r in me["roots"]} == {"cryo", "public"}
    assert c.get("/api/session").json() == {
        "auth_mode": "accounts",
        "user": "alice",
        "temporary": False,
        "setup": False,
    }
    bob = signed_in(client, "bob")
    assert {r["name"] for r in bob.get("/api/me").json()["roots"]} == {"public"}
    assert code(bob.get("/api/fs/list?path=cryo")) == (403, "access_denied")
    assert signed_in(client, "root").get("/api/me").json()["admin"] is True


def test_over_https_the_cookie_is_marked_secure(client: TestClient) -> None:
    assert "secure" in cookie_of(sign_in(browser(client, "https"), "alice"))


@pytest.mark.parametrize(
    ("user", "password"),
    [
        ("alice", "not the password"),
        ("alice", ""),
        ("alice", PASSWORD.upper()),
        ("alice", "12345678901"),
        ("alice", "x" * 300),
        ("nobody", PASSWORD),
        ("", PASSWORD),
        ("alice,root", PASSWORD),
        ("x" * 300, PASSWORD),
    ],
)
def test_a_wrong_name_and_a_wrong_password_get_the_same_answer(
    client: TestClient, user: str, password: str
) -> None:
    r = sign_in(client, user, password)
    assert code(r) == (401, "bad_credentials")
    assert r.json()["error"]["message"] == "wrong name or password"
    assert "set-cookie" not in r.headers
    assert code(client.get("/api/me")) == (401, "sign_in_required")


def test_capitals_and_spaces_around_a_name_do_not_count(client: TestClient) -> None:
    r = sign_in(client, "  Alice ")
    assert r.status_code == 200 and r.json()["user"] == "alice"


@pytest.mark.parametrize(
    "body",
    [{}, {"user": "alice"}, {"user": "alice", "password": PASSWORD, "remember": True}, ["alice", PASSWORD]],
)
def test_a_sign_in_is_a_name_and_a_password_and_nothing_else(client: TestClient, body: object) -> None:
    assert code(send(client, "POST", "/api/session", body)) == (400, "invalid_request")


def test_signing_out_ends_the_session_on_the_server(client: TestClient) -> None:
    c = browser(client)
    token = cookie_of(sign_in(c, "alice"))["value"]
    out = send(c, "DELETE", "/api/session")
    assert out.status_code == 200 and cookie_of(out)["max-age"] == "0" and cookie_of(out)["value"] == ""
    assert code(c.get("/api/me")) == (401, "sign_in_required")
    # the cookie kept by whoever copied it opens nothing any more
    kept = browser(client).get("/api/me", headers={"Cookie": f"imagebio_session={token}"})
    assert code(kept) == (401, "sign_in_required")
    assert send(browser(client), "DELETE", "/api/session").status_code == 200  # nobody signed in: fine


def test_no_header_says_who_is_asking(client: TestClient) -> None:
    proxy = {"X-Forwarded-User": "root", "X-Forwarded-Groups": "cryoem, lm"}
    assert code(client.get("/api/me", headers=proxy)) == (401, "sign_in_required")
    bob = signed_in(client, "bob")
    me = bob.get("/api/me", headers=proxy).json()
    assert (me["user"], me["groups"], me["admin"]) == ("bob", [], False)
    assert code(bob.get("/api/admin/settings", headers=proxy)) == (403, "access_denied")
    # nor does a key remember groups a header named when it was made
    made = send(bob, "POST", "/api/me/keys", {"name": "script", "days": 7}, **proxy)
    assert made.status_code == 201
    assert code(with_key(client, made.json()["key"], "/api/fs/list?path=cryo")) == (403, "access_denied")


def test_another_site_cannot_sign_anybody_in_or_out(client: TestClient) -> None:
    elsewhere = {"Origin": "http://evil.example", "Sec-Fetch-Site": "cross-site"}
    assert code(sign_in(client, "alice", **elsewhere)) == (403, "cross_site_request")
    alice = signed_in(client, "alice")
    assert code(send(alice, "DELETE", "/api/session", **elsewhere)) == (403, "cross_site_request")
    assert alice.get("/api/me").status_code == 200
    # another port of this computer is another site too
    assert code(sign_in(client, "alice", Origin="http://localhost:8888")) == (403, "cross_site_request")
    assert sign_in(browser(client), "alice", Origin="http://localhost").status_code == 200


def test_other_modes_keep_no_session(tree: Tree, tmp_path: Path) -> None:
    with make_client(tree, state_dir=tmp_path / "s1") as alone:
        assert alone.get("/api/session").json() == {
            "auth_mode": "none",
            "user": None,
            "temporary": False,
            "setup": False,
        }
        assert code(sign_in(alone, "alice")) == (400, "invalid_request")
        assert code(send(alone, "PUT", "/api/me/password", {"current": "a", "new": "b"})) == (
            400,
            "invalid_request",
        )
        assert code(send(alone, "PUT", "/api/admin/passwords", {"name": "x", "password": PASSWORD})) == (
            400,
            "invalid_request",
        )
        assert alone.app.state.accounts is None and not (tmp_path / "s1" / "accounts.json").exists()


def test_before_the_first_account_the_page_is_told_so(tree: Tree, tmp_path: Path) -> None:
    with make_client(tree, auth_mode="accounts", state_dir=tmp_path / "state") as c:
        assert c.get("/api/session").json()["setup"] is True
        assert code(sign_in(c, "alice")) == (401, "bad_credentials")  # and nobody gets in
        c.app.state.accounts.set_password("alice", PASSWORD, temporary=False)
        assert c.get("/api/session").json()["setup"] is False


# ── attempts are counted ─────────────────────────────────────────────────────
class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_a_name_from_an_address_gets_eight_tries(client: TestClient) -> None:
    here = browser(client, address="10.0.0.1")
    assert [sign_in(here, "alice", LONG).status_code for _ in range(8)] == [401] * 8
    refused = sign_in(here, "alice")  # the right password, too late
    assert code(refused) == (429, "too_many_attempts")
    assert 1 <= int(refused.headers["retry-after"]) <= 300 and "set-cookie" not in refused.headers
    assert sign_in(here, "bob").status_code == 200  # another name from there
    assert sign_in(browser(client, address="10.0.0.2"), "alice").status_code == 200  # alice from elsewhere


def test_a_success_starts_the_name_afresh_but_not_the_address() -> None:
    clock = Clock()
    attempts = Attempts({"pair": 3, "address": 5}, 60.0, clock)
    for i in range(20):  # twenty people sign in from one address, each at the first try
        who = [("address", "10.0.0.1"), ("pair", f"user{i} from 10.0.0.1")]
        assert attempts.begin(who) == 0
        attempts.succeeded(who)
    who = [("address", "10.0.0.1"), ("pair", "alice from 10.0.0.1")]
    assert attempts.begin(who) == 0 and attempts.begin(who) == 0
    attempts.succeeded(who)  # one wrong, then right: alice starts afresh here, the address keeps one
    for _ in range(3):
        assert attempts.begin(who) == 0
    assert attempts.begin(who) > 0
    other = [("address", "10.0.0.1"), ("pair", "bob from 10.0.0.1")]
    assert attempts.begin(other) == 0  # the address: 1 + 3 + 1 = 5
    assert attempts.begin([("address", "10.0.0.1"), ("pair", "carol from 10.0.0.1")]) > 0
    clock.now += 61
    assert attempts.begin(who) == 0  # forgotten after the window


def test_an_address_gets_thirty_tries_whatever_the_names(client: TestClient) -> None:
    here = browser(client, address="10.0.0.1")
    assert {sign_in(here, f"user{i}", LONG).status_code for i in range(30)} == {401}
    assert code(sign_in(here, "alice")) == (429, "too_many_attempts")
    assert sign_in(browser(client, address="10.0.0.2"), "alice").status_code == 200


def test_a_name_gets_forty_tries_whatever_the_addresses(client: TestClient) -> None:
    answers = [
        sign_in(browser(client, address=f"10.0.{i // 5}.{i % 5 + 1}"), "alice", LONG).status_code
        for i in range(41)
    ]
    assert answers == [401] * 40 + [429]
    assert sign_in(browser(client, address="10.9.9.9"), "bob").status_code == 200


def test_the_current_password_is_not_guessed_from_a_session(client: TestClient) -> None:
    alice = signed_in(client, "alice")
    for _ in range(8):
        assert code(send(alice, "PUT", "/api/me/password", {"current": LONG, "new": OTHER})) == (
            401,
            "bad_credentials",
        )
    assert code(send(alice, "PUT", "/api/me/password", {"current": PASSWORD, "new": OTHER})) == (
        429,
        "too_many_attempts",
    )
    assert alice.get("/api/me").status_code == 200  # the session goes on
    assert sign_in(browser(client), "alice").status_code == 200  # and signing in is not closed by it


# ── passwords ────────────────────────────────────────────────────────────────
def test_changing_one_s_password(client: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="imagebio")
    alice, elsewhere, bob = signed_in(client, "alice"), signed_in(client, "alice"), signed_in(client, "bob")
    url = "/api/me/password"
    assert code(send(alice, "PUT", url, {"current": "not it at all", "new": OTHER})) == (
        401,
        "bad_credentials",
    )
    assert alice.get("/api/me").status_code == 200  # a wrong password is not the end of the session
    assert code(send(alice, "PUT", url, {"current": PASSWORD, "new": "short"})) == (400, "invalid_request")
    assert code(send(alice, "PUT", url, {"current": PASSWORD, "new": PASSWORD})) == (400, "invalid_request")
    assert code(send(alice, "PUT", url, {"current": PASSWORD})) == (400, "invalid_request")
    assert code(send(alice, "PUT", url, {"current": PASSWORD, "new": 12345678901})) == (
        400,
        "invalid_request",
    )
    assert code(send(alice, "PUT", url, {"current": PASSWORD, "new": OTHER, "user": "bob"})) == (
        400,
        "invalid_request",
    )
    done = send(alice, "PUT", url, {"current": PASSWORD, "new": OTHER})
    assert done.status_code == 200 and done.json() == {"user": "alice", "temporary": False}
    assert done.headers["cache-control"] == "no-store" and OTHER not in done.text
    assert alice.get("/api/me").status_code == 200  # this session goes on
    assert code(elsewhere.get("/api/me")) == (401, "sign_in_required")  # the others end
    assert bob.get("/api/me").status_code == 200
    assert code(sign_in(browser(client), "alice")) == (401, "bad_credentials")
    assert sign_in(browser(client), "alice", OTHER).status_code == 200
    # said in the server's log, not in the administrators' (a user cannot write that one)
    said = [r.getMessage() for r in caplog.records if "password changed" in r.getMessage()]
    assert said == ["account alice: password changed by its owner"]
    assert OTHER not in caplog.text and PASSWORD not in caplog.text
    assert not any(line["by"] == "alice" for line in client.app.state.store.log())


def test_a_password_given_by_an_administrator_opens_nothing_but_the_choice_of_one_s_own(
    client: TestClient,
) -> None:
    root = signed_in(client, "root")
    made = send(root, "PUT", "/api/admin/passwords", {"name": "carol", "password": GIVEN})
    assert made.status_code == 200 and GIVEN not in made.text
    row = next(a for a in made.json()["accounts"] if a["name"] == "carol")
    assert (row["password"], row["temporary"], row["sessions"]) == (True, True, 0)
    carol = browser(client)
    assert sign_in(carol, "carol", GIVEN).json() == {"user": "carol", "temporary": True}
    assert carol.get("/api/session").json()["temporary"] is True
    for url in ("/api/me", "/api/fs/roots", "/api/me/keys", "/api/datasets/info?path=public/gray16.tif"):
        assert code(carol.get(url)) == (403, "password_change_required"), url
    assert code(send(carol, "POST", "/api/me/keys", {"name": "k", "days": 1})) == (
        403,
        "password_change_required",
    )
    chosen = send(carol, "PUT", "/api/me/password", {"current": GIVEN, "new": OTHER})
    assert chosen.status_code == 200 and chosen.json()["temporary"] is False
    assert carol.get("/api/me").json()["user"] == "carol"
    log = client.app.state.store.log()
    assert log[0]["by"] == "root" and "carol" in log[0]["what"] and GIVEN not in json.dumps(log)


# ── what administrators do to accounts ───────────────────────────────────────
def test_accounts_are_for_administrators_and_a_body_is_read_only_once_one_is_known(
    client: TestClient,
) -> None:
    alice = signed_in(client, "alice")
    assert code(send(alice, "PUT", "/api/admin/passwords", {"name": "bob", "password": GIVEN})) == (
        403,
        "access_denied",
    )
    assert code(alice.request("PUT", "/api/admin/passwords", content=b"x" * 400_000, headers=JSON)) == (
        403,
        "access_denied",
    )
    assert code(send(alice, "DELETE", "/api/admin/passwords?name=bob")) == (403, "access_denied")
    assert sign_in(browser(client), "bob").status_code == 200  # nothing happened to bob
    root = signed_in(client, "root")
    for body in (
        {"name": "carol"},
        {"name": "carol", "password": "short"},
        {"name": "Carol", "password": GIVEN},
    ):
        assert code(send(root, "PUT", "/api/admin/passwords", body)) == (400, "invalid_request")
    assert code(send(root, "PUT", "/api/admin/passwords", {"name": "root", "password": GIVEN})) == (
        403,
        "access_denied",
    )


def test_an_administrator_resets_and_removes(client: TestClient) -> None:
    root, bob = signed_in(client, "root"), signed_in(client, "bob")
    store = client.app.state.store
    store.set_account("bob", ["lm"], False, by="root", version=store.version)
    assert send(root, "PUT", "/api/admin/passwords", {"name": "bob", "password": GIVEN}).status_code == 200
    assert code(bob.get("/api/me")) == (401, "sign_in_required")  # his sessions ended
    assert code(sign_in(browser(client), "bob")) == (401, "bad_credentials")
    assert sign_in(browser(client), "bob", GIVEN).json()["temporary"] is True
    gone = send(root, "DELETE", "/api/admin/passwords?name=bob")
    assert gone.status_code == 200
    assert "bob" not in {a["name"] for a in gone.json()["accounts"]}  # his groups went with him
    assert code(sign_in(browser(client), "bob", GIVEN)) == (401, "bad_credentials")
    assert code(send(root, "DELETE", "/api/admin/passwords?name=bob")) == (404, "not_found")
    assert code(send(root, "DELETE", "/api/admin/passwords?name=root")) == (403, "access_denied")
    what = [line["what"] for line in store.log()]
    assert any("bob" in w and "supprimé" in w for w in what) and GIVEN not in json.dumps(store.log())


def test_groups_are_given_to_names_as_accounts_are_named(client: TestClient) -> None:
    root = signed_in(client, "root")
    version = root.get("/api/admin/settings").json()["version"]
    body = {"version": version, "name": "Bob", "groups": ["lm"], "admin": False}
    assert code(send(root, "PUT", "/api/admin/accounts", body)) == (400, "invalid_request")
    assert send(root, "PUT", "/api/admin/accounts", {**body, "name": "bob"}).status_code == 200
    assert signed_in(client, "bob").get("/api/me").json()["groups"] == ["lm"]


# ── personal keys beside sessions ────────────────────────────────────────────
def test_a_key_reads_for_its_owner_and_is_no_session(client: TestClient) -> None:
    alice = signed_in(client, "alice")
    key = make_key(alice)
    me = with_key(client, key).json()
    assert (me["user"], me["groups"], me["admin"]) == ("alice", ["cryoem"], False)
    assert with_key(client, key, "/api/fs/list?path=cryo").status_code == 200
    assert code(alice.get("/api/me", headers={"Authorization": f"Bearer {key}"})) == (
        401,
        "authentication_required",
    )  # a key and a session together: no telling which is meant
    written = browser(client).put(
        "/api/me/password",
        content=json.dumps({"current": PASSWORD, "new": OTHER}),
        headers={**JSON, "Authorization": f"Bearer {key}"},
    )
    assert code(written) == (403, "read_only_key")
    assert code(with_key(client, "ibk_" + "x" * 43)) == (401, "authentication_required")


def test_accounts_are_not_in_the_backups(client: TestClient, tmp_path: Path) -> None:
    from imagebio.live import backup

    signed_in(client, "alice")
    state = tmp_path / "state"
    kept = json.loads((state / "accounts.json").read_text())["accounts"]["alice"]
    made = backup.backup(client.app.state.settings, tmp_path / "backups", None)
    files = [p for p in Path(made).rglob("*") if p.is_file()]
    assert files and not any(p.name.startswith("accounts") for p in files)
    for p in files:
        raw = p.read_bytes()
        assert kept["scrypt"]["hash"].encode() not in raw and kept["sessions"][0]["hash"].encode() not in raw


# ── what an independent review found ─────────────────────────────────────────
def test_a_reset_that_lands_during_a_change_is_not_undone(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    alice, root = signed_in(client, "alice"), signed_in(client, "root")
    real = AccountStore.proof

    def proof_then_reset(self: AccountStore, name: str, password: object) -> str | None:
        out = real(self, name, password)
        if name == "alice" and password == PASSWORD:  # the administrator acts in between
            done = send(root, "PUT", "/api/admin/passwords", {"name": "alice", "password": GIVEN})
            assert done.status_code == 200
        return out

    monkeypatch.setattr(AccountStore, "proof", proof_then_reset)
    assert code(send(alice, "PUT", "/api/me/password", {"current": PASSWORD, "new": OTHER})) == (
        401,
        "bad_credentials",
    )
    monkeypatch.setattr(AccountStore, "proof", real)
    assert code(sign_in(browser(client), "alice", OTHER)) == (401, "bad_credentials")
    assert sign_in(browser(client), "alice", GIVEN).json()["temporary"] is True


def test_a_removal_that_lands_during_a_sign_in_or_a_change_is_not_undone(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    bob, root = signed_in(client, "bob"), signed_in(client, "root")
    real = AccountStore.proof

    def proof_then_remove(self: AccountStore, name: str, password: object) -> str | None:
        out = real(self, name, password)
        if name == "bob" and out is not None:
            assert send(root, "DELETE", "/api/admin/passwords?name=bob").status_code in (200, 404)
        return out

    monkeypatch.setattr(AccountStore, "proof", proof_then_remove)
    assert code(sign_in(browser(client), "bob")) == (401, "bad_credentials")
    monkeypatch.setattr(AccountStore, "proof", real)
    assert not client.app.state.accounts.has("bob")
    assert code(bob.get("/api/me")) == (401, "sign_in_required")


def test_a_flood_of_names_does_not_give_a_name_a_fresh_start() -> None:
    clock = Clock()
    attempts = Attempts({"name": 3, "address": 10**6}, 60.0, clock, room=100)
    target = [("name", "alice")]
    assert [attempts.begin(target) for _ in range(3)] == [0, 0, 0] and attempts.begin(target) > 0
    flood = [attempts.begin([("name", f"n{i}")]) for i in range(1000)]
    assert sum(1 for wait in flood if wait == 0) == 99  # room for 99 more, then refused
    assert all(wait >= 1 for wait in flood[99:])
    assert attempts.begin(target) > 0  # alice's count was not dropped to make room
    clock.now += 61  # what no longer counts makes room again
    assert attempts.begin([("name", "somebody new")]) == 0 and attempts.begin(target) == 0


@pytest.mark.parametrize(
    ("host", "key"),
    [
        ("192.0.2.7", "192.0.2.7"),
        ("2001:db8:1:2:aaaa:bbbb:cccc:dddd", "2001:db8:1:2::/64"),
        ("2001:db8:1:2::1", "2001:db8:1:2::/64"),
        ("2001:db8:1:3::1", "2001:db8:1:3::/64"),
        ("::ffff:192.0.2.7", "192.0.2.7"),
        ("", "unknown"),
        ("not an address", "unknown"),
    ],
)
def test_one_computer_is_one_address_whatever_ipv6_lets_it_use(host: str, key: str) -> None:
    assert address_key(host) == key


def test_an_ipv6_computer_does_not_get_more_tries_by_changing_address(client: TestClient) -> None:
    answers = [
        sign_in(browser(client, address=f"2001:db8:1:2::{i + 1:x}"), "alice", LONG).status_code
        for i in range(9)
    ]
    assert answers == [401] * 8 + [429]


@pytest.mark.parametrize(
    ("user", "password"),
    [("alice", 12345678901), ("alice", None), ("alice", [PASSWORD]), (["alice"], PASSWORD), (None, PASSWORD)],
)
def test_what_is_not_text_is_a_request_badly_made_and_is_not_counted(
    client: TestClient, user: object, password: object
) -> None:
    here = browser(client, address="10.0.0.1")
    for _ in range(40):
        r = send(here, "POST", "/api/session", {"user": user, "password": password})
        assert code(r) == (400, "invalid_request") and "set-cookie" not in r.headers
    assert sign_in(here, "alice").status_code == 200


def test_a_new_password_revokes_the_personal_keys(client: TestClient) -> None:
    alice, bob = signed_in(client, "alice"), signed_in(client, "bob")
    mine, his = make_key(alice), make_key(bob)
    assert send(alice, "PUT", "/api/me/password", {"current": PASSWORD, "new": OTHER}).status_code == 200
    assert code(with_key(client, mine)) == (401, "authentication_required")
    assert with_key(client, his).status_code == 200
    root = signed_in(client, "root")
    assert send(root, "PUT", "/api/admin/passwords", {"name": "bob", "password": GIVEN}).status_code == 200
    assert code(with_key(client, his)) == (401, "authentication_required")


def test_the_key_of_an_account_that_is_gone_opens_nothing(client: TestClient) -> None:
    key = make_key(signed_in(client, "bob"))
    client.app.state.accounts.remove("bob")  # by another hand than the routes: the key is still in its file
    assert code(with_key(client, key)) == (401, "authentication_required")


def test_checking_passwords_does_not_take_the_server(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    release, inside, peak = threading.Event(), [0], [0]
    count = threading.Lock()

    def slow(self: AccountStore, name: str, password: object) -> str | None:
        with count:
            inside[0] += 1
            peak[0] = max(peak[0], inside[0])
        release.wait(20)
        with count:
            inside[0] -= 1
        return None

    monkeypatch.setattr(AccountStore, "sign_in", slow)

    async def scenario() -> tuple[Any, list[Any]]:
        transport = httpx.ASGITransport(app=client.app, client=("10.0.0.9", 1234))
        async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as http:
            tries = [
                asyncio.create_task(
                    http.post("/api/session", json={"user": f"user{i}", "password": PASSWORD})
                )
                for i in range(25)
            ]
            await asyncio.sleep(0.5)
            try:  # the rest of the server answers while passwords are checked
                others = [
                    await asyncio.wait_for(http.get(url), 5)
                    for url in ("/healthz", "/api/session", "/api/me")
                ]
            finally:
                release.set()
            return others, await asyncio.gather(*tries)

    others, answers = asyncio.run(scenario())
    assert [r.status_code for r in others] == [200, 200, 401]
    assert peak[0] == 2  # two at once, whatever arrives
    codes = [a.status_code for a in answers]
    assert codes.count(401) == 18 and codes.count(429) == 7  # two checked, sixteen waited, seven sent away
    assert all(a.headers["retry-after"] == "2" for a in answers if a.status_code == 429)
    # those sent away were not attempts: the address has 30 - 18 = 12 tries left
    here = browser(client, address="10.0.0.9")
    assert [sign_in(here, f"other{i}", LONG).status_code for i in range(13)] == [401] * 12 + [429]


def test_a_removal_that_failed_half_way_can_be_asked_again(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, bob = signed_in(client, "root"), signed_in(client, "bob")
    key = make_key(bob)
    store = client.app.state.store
    store.set_account("bob", ["lm"], False, by="root", version=store.version)
    accounts = client.app.state.accounts
    real = accounts.remove
    monkeypatch.setattr(accounts, "remove", lambda name: (_ for _ in ()).throw(OSError(28, "No space left")))
    assert send(root, "DELETE", "/api/admin/passwords?name=bob").status_code == 500
    assert code(with_key(client, key)) == (401, "authentication_required")  # the key went first
    monkeypatch.setattr(accounts, "remove", real)
    assert send(root, "DELETE", "/api/admin/passwords?name=bob").status_code == 200
    assert not accounts.has("bob") and not store.given("bob")
    assert code(send(root, "DELETE", "/api/admin/passwords?name=bob")) == (404, "not_found")


def test_accounts_that_cannot_be_read_are_an_error_not_a_first_start(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    alice = signed_in(client, "alice")
    real = Path.read_bytes

    def failing(self: Path) -> bytes:
        if self.name == "accounts.json":
            raise PermissionError(13, "Permission denied")
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", failing)
    client.app.state.accounts._looked_at = 0.0
    for c in (client, alice):
        r = c.get("/api/session")
        assert code(r) == (503, "accounts_unavailable") and "accounts.json" not in r.text
    assert code(alice.get("/api/me")) == (503, "accounts_unavailable")  # not "signed out"
    assert code(sign_in(browser(client), "alice")) == (503, "accounts_unavailable")
    monkeypatch.setattr(Path, "read_bytes", real)
    assert alice.get("/api/me").json()["user"] == "alice"


def test_an_administrator_made_in_the_page_does_not_take_over_one_of_the_file(client: TestClient) -> None:
    store = client.app.state.store
    store.set_account("alice", ["cryoem"], True, by="root", version=store.version)
    alice = signed_in(client, "alice")
    assert alice.get("/api/me").json()["admin"] is True
    for refused in (
        send(alice, "PUT", "/api/admin/passwords", {"name": "root", "password": GIVEN}),
        send(alice, "DELETE", "/api/admin/passwords?name=root"),
    ):
        assert code(refused) == (403, "access_denied")
        assert "command line" in refused.json()["error"]["message"]
    assert sign_in(browser(client), "root").status_code == 200
    assert code(send(alice, "PUT", "/api/admin/passwords", {"name": "alice", "password": GIVEN})) == (
        400,
        "invalid_request",
    )  # one's own password is changed with the current one
    assert code(send(alice, "DELETE", "/api/admin/passwords?name=alice")) == (400, "invalid_request")


def test_a_served_request_cannot_say_it_comes_from_elsewhere(client: TestClient) -> None:
    """Served as `imagebio serve` serves it, on a real socket: a program of this computer that
    names another address in each attempt is still one address making attempts."""
    import uvicorn

    from imagebio.api.cli import server_options

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    options = {**server_options(client.app.state.settings), "host": "127.0.0.1", "port": port}
    server = uvicorn.Server(
        uvicorn.Config(client.app, **{**options, "log_level": "error", "lifespan": "off"})
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(200):
            if server.started:
                break
            time.sleep(0.05)
        assert server.started
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False) as http:
            answers = [
                http.post(
                    "/api/session",
                    json={"user": "alice", "password": f"a wrong guess number {i}"},
                    headers={"X-Forwarded-For": f"203.0.113.{i + 1}", "X-Forwarded-Proto": "https"},
                ).status_code
                for i in range(9)
            ]
            assert answers == [401] * 8 + [429]
            # nor that it came over https: the cookie of a plain connection is not marked
            # Secure, which a browser would refuse to keep
            made = http.post(
                "/api/session",
                json={"user": "bob", "password": PASSWORD},
                headers={"X-Forwarded-Proto": "https"},
            )
            assert made.status_code == 200 and "secure" not in made.headers["set-cookie"].lower()
    finally:
        server.should_exit = True
        thread.join(10)


# ── what a second, independent review found (of the code as rewritten) ───────
def key_made_meanwhile(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, owner: TestClient, made: list[str]
) -> None:
    """Have ``owner`` (a session still open) make a key at the worst moment: once the keys of
    the account were revoked, and before its new password is in force."""
    real = AccountStore.set_password

    def set_password(self: AccountStore, name: str, password: str, **how: Any) -> bool:
        if not made:
            made.append(make_key(owner))
        return real(self, name, password, **how)

    monkeypatch.setattr(AccountStore, "set_password", set_password)


def test_a_key_made_while_an_administrator_gives_another_password_opens_nothing(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Revoking the keys, then changing the password, are two steps: a session of the account
    (somebody who knows they are being locked out) made a key in between, and kept reading
    with it for a year."""
    bob, root, made = signed_in(client, "bob"), signed_in(client, "root"), []
    key_made_meanwhile(client, monkeypatch, bob, made)
    assert send(root, "PUT", "/api/admin/passwords", {"name": "bob", "password": GIVEN}).status_code == 200
    assert made and code(with_key(client, made[0])) == (401, "authentication_required")
    assert code(with_key(client, made[0], "/api/fs/list?path=public")) == (401, "authentication_required")
    assert client.app.state.keys.of("bob") == []  # and it is off the lists
    assert code(bob.get("/api/me")) == (401, "sign_in_required")


def test_a_key_made_while_its_owner_changes_password_opens_nothing(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same from another session of the account: the one a thief holds, while the owner
    changes the password to put them out."""
    owner, thief, made = signed_in(client, "alice"), signed_in(client, "alice"), []
    key_made_meanwhile(client, monkeypatch, thief, made)
    assert send(owner, "PUT", "/api/me/password", {"current": PASSWORD, "new": OTHER}).status_code == 200
    assert made and code(with_key(client, made[0])) == (401, "authentication_required")
    assert client.app.state.keys.of("alice") == []
    assert code(thief.get("/api/me")) == (401, "sign_in_required")
    monkeypatch.undo()
    monkeypatch.setattr(accounts_module, "_COST", {"n": 2**14, "r": 8, "p": 1})
    assert with_key(client, make_key(owner)).json()["user"] == "alice"  # a key of the new password reads


def test_a_key_made_just_after_the_command_line_gave_another_password_opens_nothing(
    client: TestClient, tmp_path: Path
) -> None:
    """A running server looks at the file of accounts once a second: for that long a session
    the command line just closed is still believed, and could make a key that then outlived
    the password."""
    from imagebio.admin.keys import KeyStore

    bob = signed_in(client, "bob")
    before = make_key(bob)
    client.app.state.accounts._looked_at = time.monotonic() + 3600  # the second that follows, held open
    KeyStore(tmp_path / "state").revoke_all("bob")  # what 'imagebio account set bob' does
    AccountStore(tmp_path / "state").set_password("bob", GIVEN, temporary=False)
    KeyStore(tmp_path / "state").revoke_all("bob")
    assert bob.get("/api/me").status_code == 200  # still believed, for a second
    after = make_key(bob)
    for key in (before, after):
        assert code(with_key(client, key)) == (401, "authentication_required")
    client.app.state.accounts._looked_at = 0.0
    assert code(bob.get("/api/me")) == (401, "sign_in_required")
    assert code(with_key(client, after)) == (401, "authentication_required")
    assert with_key(client, make_key(signed_in(client, "bob", GIVEN))).json()["user"] == "bob"


def test_a_key_is_worth_the_password_it_was_made_under(client: TestClient, tmp_path: Path) -> None:
    """Whatever revokes or forgets to: a key whose file says nothing of a password, or names
    another one, reads nothing where accounts are kept here."""
    key = make_key(signed_in(client, "bob"))
    assert with_key(client, key).status_code == 200
    kept = tmp_path / "state" / "keys.json"
    data = json.loads(kept.read_text())
    (record,) = data["keys"].values() if isinstance(data["keys"], dict) else data["keys"]
    assert record["account"] == client.app.state.accounts.password_id("bob")
    for other in ("0" * 16, "", None, 7):
        record["account"] = other
        kept.write_text(json.dumps(data))
        client.app.state.keys._looked_at = 0.0
        assert code(with_key(client, key)) == (401, "authentication_required"), other
    del record["account"]
    kept.write_text(json.dumps(data))
    client.app.state.keys._looked_at = 0.0
    assert code(with_key(client, key)) == (401, "authentication_required")


@pytest.mark.parametrize("content", [b"", b'{"schema": "imagebio.accou', b'{"schema": "something else"}'])
def test_accounts_that_are_damaged_are_an_error_not_a_first_start(
    client: TestClient, tmp_path: Path, content: bytes
) -> None:
    """A file cut short read as "no account yet": the page gave the first-start instructions,
    and a sign-out by anybody, signed in or not, put an empty file in its place."""
    alice = signed_in(client, "alice")
    kept = tmp_path / "state" / "accounts.json"
    kept.write_bytes(content)
    client.app.state.accounts._looked_at = 0.0
    stranger = browser(client)
    stranger.cookies.set("imagebio_session", "t" * 43)
    for c in (client, alice, stranger):
        r = c.get("/api/session")
        assert code(r) == (503, "accounts_unavailable") and "accounts.json" not in r.text
        send(c, "DELETE", "/api/session")
        assert kept.read_bytes() == content
    assert code(sign_in(browser(client), "alice")) == (503, "accounts_unavailable")
    assert code(alice.get("/api/me")) == (503, "accounts_unavailable")
    assert [p.name for p in (tmp_path / "state").iterdir() if ".unusable-" in p.name] == []
    # the command line mends it: the damaged file is kept beside the new one
    AccountStore(tmp_path / "state").set_password("alice", OTHER, temporary=False)
    assert sign_in(browser(client), "alice", OTHER).status_code == 200
    assert len([p for p in (tmp_path / "state").iterdir() if ".unusable-" in p.name]) == 1


def test_signing_out_without_a_session_writes_nothing(client: TestClient, tmp_path: Path) -> None:
    kept = tmp_path / "state" / "accounts.json"
    signed_in(client, "alice")
    before = (kept.stat().st_ino, kept.stat().st_mtime_ns)
    stranger = browser(client)
    for value in ("t" * 43, "x", ""):
        stranger.cookies.set("imagebio_session", value)
        assert send(stranger, "DELETE", "/api/session").status_code == 200
    assert send(browser(client), "DELETE", "/api/session").status_code == 200
    assert (kept.stat().st_ino, kept.stat().st_mtime_ns) == before


def test_a_temporary_password_is_not_kept_under_another_spelling(client: TestClient) -> None:
    """Passwords are compared as typed (NFKC): the same one written with a ligature passed for
    a new one, and the password an administrator knew stayed."""
    root, given = signed_in(client, "root"), "ﬁrst password given"  # the ligature fi
    assert send(root, "PUT", "/api/admin/passwords", {"name": "bob", "password": given}).status_code == 200
    bob = browser(client)
    assert sign_in(bob, "bob", given).json()["temporary"] is True
    for same in ("first password given", given, "ﬁrst password given"):
        r = send(bob, "PUT", "/api/me/password", {"current": given, "new": same})
        assert code(r) == (400, "invalid_request"), same
    assert bob.get("/api/session").json()["temporary"] is True
    assert send(bob, "PUT", "/api/me/password", {"current": given, "new": OTHER}).status_code == 200


@pytest.mark.parametrize("name", [["root"], {"root": 1}, 7, None, True])
def test_what_is_not_a_name_is_a_request_badly_made(client: TestClient, name: object) -> None:
    """It was looked up among the administrators of the file before being checked: a list is
    not hashable, and the server answered with an error of its own (500)."""
    root = signed_in(client, "root")
    assert code(send(root, "PUT", "/api/admin/passwords", {"name": name, "password": GIVEN})) == (
        400,
        "invalid_request",
    )


def test_without_names_the_network_is_answered_under_an_address_only(tree: Tree, tmp_path: Path) -> None:
    """Reachable from the network with no allowed_hosts, the server answered under any name:
    a page of another site that points a name of its own at the server (DNS rebinding) could
    then talk to the sign-in page as if it were its own."""
    with make_client(tree, auth_mode="accounts", host="0.0.0.0", state_dir=tmp_path / "state") as c:
        c.app.state.accounts.set_password("alice", PASSWORD, temporary=False)
        for host, status in (
            ("192.168.1.20", 200),
            ("192.168.1.20:8000", 200),
            ("[2001:db8::1]:8000", 200),
            ("[::1]", 200),
            ("localhost:8000", 200),
            ("127.0.0.1", 200),
            ("evil.example", 403),
            ("imagebio.lab", 403),
            ("192.168.1.20.evil.example", 403),
            ("192.168.1", 403),
            ("0x7f.1", 403),
            ("2130706433", 403),
            ("[evil.example]", 403),
            ("", 403),
        ):
            r = c.get("/api/session", headers={"Host": host})
            assert r.status_code == status, host
            if status == 403:
                assert r.json()["error"]["code"] == "forbidden_host" and "allowed_hosts" in r.text
        refused = sign_in(browser(c), "alice", Host="evil.example")
        assert code(refused)[1] == "forbidden_host" and "set-cookie" not in refused.headers
        assert (
            sign_in(
                browser(c), "alice", Host="192.168.1.20:8000", Origin="http://192.168.1.20:8000"
            ).status_code
            == 200
        )
        assert c.get("/healthz", headers={"Host": "imagebio"}).status_code == 200  # health checks: any name
        # somebody who typed a name in a browser is told what to do, and nothing of the request
        page = c.get("/", headers={"Host": "imagebio.lab", "Accept": "text/html,*/*;q=0.8"})
        assert page.status_code == 403 and page.headers["content-type"].startswith("text/html")
        assert "allowed_hosts" in page.text and "imagebio.lab" not in page.text and "<script" not in page.text
        assert "default-src 'none'" in page.headers["content-security-policy"]
    with make_client(
        tree,
        auth_mode="accounts",
        host="0.0.0.0",
        allowed_hosts=frozenset({"imagebio.lab"}),
        state_dir=tmp_path / "named",
    ) as named:
        # once names are given, they are the only ones: an address is listed like a name
        assert named.get("/api/session", headers={"Host": "imagebio.lab"}).status_code == 200
        assert named.get("/api/session", headers={"Host": "192.168.1.20"}).status_code == 403
    with make_client(
        tree, auth_mode="proxy", host="0.0.0.0", trust_network=True, state_dir=tmp_path / "proxy"
    ) as proxied:
        # behind a proxy nothing changes: the proxy is what the network reaches
        assert code(proxied.get("/api/me", headers={"Host": "evil.example"})) == (
            401,
            "authentication_required",
        )


def test_a_small_picture_kept_by_the_browser_is_kept_for_its_reader(client: TestClient) -> None:
    """Thumbnails may be shown again for five minutes without asking the server: without
    ``Vary``, also to the next person who signs in on that browser."""
    alice = signed_in(client, "alice")
    for url in ("/api/datasets/thumb?path=public/gray16.tif", "/api/live/thumb?path=public/gray16.tif"):
        r = alice.get(url)
        assert r.status_code == 200 and "max-age=300" in r.headers["cache-control"], url
        assert {v.strip().lower() for v in r.headers["vary"].split(",")} >= {"cookie", "authorization"}
        again = alice.get(url, headers={"If-None-Match": r.headers["etag"]})
        assert again.status_code == 304 and "cookie" in again.headers["vary"].lower()
