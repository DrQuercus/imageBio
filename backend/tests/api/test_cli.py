from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import mrcfile
import numpy as np
import pytest

from imagebio.api import cli
from imagebio.live.index import Index


@pytest.fixture(autouse=True)
def own_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """`serve` looks at the Live index when it starts: never at the one of whoever runs the tests."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg"))
    return tmp_path / "xdg" / "imagebio"


def test_info_prints_the_dataset_description(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    with mrcfile.new(tmp_path / "a.mrc") as m:
        m.set_data(np.zeros((6, 8), np.float32))
        m.voxel_size = 1.5
    assert cli.main(["info", str(tmp_path / "a.mrc")]) == 0
    info = json.loads(capsys.readouterr().out)
    assert info["format"] == "mrc" and info["shape"]["x"] == 8 and info["calibration"]["x"]["value"] == 1.5


def test_info_errors_are_friendly(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    assert cli.main(["info", str(tmp_path / "missing.mrc")]) == 2
    err = capsys.readouterr().err
    assert "file not found: missing.mrc" in err and "Traceback" not in err
    (tmp_path / "notes.txt").write_text("x")
    assert cli.main(["info", str(tmp_path / "notes.txt")]) == 2


def test_serve_builds_settings_and_starts_uvicorn(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys):
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: calls.append({"app": app, **kw}))
    (tmp_path / "data").mkdir()
    assert cli.main(["serve", "--local", str(tmp_path / "data"), "--port", "9123"]) == 0
    assert calls[0]["host"] == "127.0.0.1" and calls[0]["port"] == 9123
    settings = calls[0]["app"].state.settings
    assert settings.auth_mode == "none" and [r.name for r in settings.roots] == ["data"]
    assert "http://127.0.0.1:9123" in capsys.readouterr().out

    cfg = tmp_path / "imagebio.toml"
    cfg.write_text(f'[auth]\nmode = "proxy"\n[[roots]]\nname = "lab"\npath = "{tmp_path / "data"}"\n')
    assert cli.main(["serve", "--config", str(cfg)]) == 0
    assert calls[1]["port"] == 8000 and calls[1]["app"].state.settings.auth_mode == "proxy"
    assert cli.main(["serve", "--config", str(cfg), "--port", "8100"]) == 0 and calls[2]["port"] == 8100


def test_serve_local_can_name_alert_channels(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys):
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: calls.append({"app": app, **kw}))
    (tmp_path / "data").mkdir()
    args = [
        "serve",
        "--local",
        str(tmp_path / "data"),
        "--ntfy",
        "https://ntfy.sh/my-topic",
        "--webhook",
        "https://x.example/hook",
    ]
    assert cli.main(args) == 0
    channels = calls[0]["app"].state.settings.alert_channels
    assert [(c.name, c.kind, c.url) for c in channels] == [
        ("ntfy", "ntfy", "https://ntfy.sh/my-topic"),
        ("webhook", "webhook", "https://x.example/hook"),
    ]
    assert "my-topic" not in capsys.readouterr().out  # an address is a secret: not echoed
    assert cli.main(["serve", "--local", str(tmp_path / "data"), "--ntfy", "ftp://x/y"]) == 2
    assert "http(s) address" in capsys.readouterr().err
    cfg = tmp_path / "imagebio.toml"
    cfg.write_text(f'[[roots]]\nname = "lab"\npath = "{tmp_path / "data"}"\n')
    assert cli.main(["serve", "--config", str(cfg), "--ntfy", "https://ntfy.sh/my-topic"]) == 2
    assert "declare [[alerts.channels]]" in capsys.readouterr().err
    assert len(calls) == 1


def test_serve_configuration_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys):
    monkeypatch.setattr("uvicorn.run", lambda *a, **kw: pytest.fail("the server must not start"))
    assert cli.main(["serve", "--local", str(tmp_path / "nope")]) == 2
    assert "not a directory" in capsys.readouterr().err
    bad = tmp_path / "bad.toml"
    bad.write_text('[server]\nhost = "0.0.0.0"\n')
    assert cli.main(["serve", "--config", str(bad)]) == 2
    assert "refusing to listen on 0.0.0.0" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        cli.main(["serve"])  # neither --config nor --local


def test_serve_refuses_an_index_it_cannot_use(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys, own_state
):
    """After a rollback to the previous version, or on a damaged file: one line that says what
    to do, when the server starts, not an error at the first request of the Live mode."""
    monkeypatch.setattr("uvicorn.run", lambda *a, **kw: pytest.fail("the server must not start"))
    (tmp_path / "data").mkdir()
    own_state.mkdir(parents=True)
    Index(own_state / "live.sqlite").close()
    with sqlite3.connect(own_state / "live.sqlite") as db:
        db.execute("UPDATE meta SET value = '99' WHERE key = 'schema_version'")
    assert cli.main(["serve", "--local", str(tmp_path / "data")]) == 2
    err = capsys.readouterr().err
    assert "written by a newer imageBio (index version 99" in err and "restore the backup" in err
    assert "Traceback" not in err and str(own_state) not in err

    for leftover in own_state.iterdir():
        leftover.unlink()
    (own_state / "live.sqlite").write_bytes(b"what a failing disk leaves" * 400)
    assert cli.main(["serve", "--local", str(tmp_path / "data")]) == 2
    err = capsys.readouterr().err
    assert "the Live index cannot be opened" in err and "restore a backup" in err


def test_simulate_writes_a_session_a_scanner_understands(tmp_path, capsys):
    """`imagebio simulate` against the real clock: a short run, then the files are checked."""
    from imagebio.live.layout import category_of, classify

    session = tmp_path / "session"
    assert cli.main(["simulate", str(session), "--rate", "36000", "--count", "3", "--size", "32"]) == 0
    out = capsys.readouterr().out
    assert "3 exposures started, 0 file(s) left unfinished" in out
    data = session / "Images-Disc1/GridSquare_1000000/Data"
    names = sorted(p.name for p in data.iterdir())
    assert len(names) == 12  # image, movie, preview and metadata for each exposure
    exposures = {classify(n).exposure for n in names}  # type: ignore[union-attr]
    assert len(exposures) == 3 and all(
        category_of("Images-Disc1/GridSquare_1000000/Data", e) == "data" for e in exposures
    )
    with mrcfile.open(data / next(n for n in names if n.endswith("_Fractions.mrc"))) as m:
        assert m.data.shape == (6, 32, 32)
    for bad in (["--rate", "0"], ["--size", "8"], ["--count", "-1"]):
        assert cli.main(["simulate", str(tmp_path / "x"), *bad]) == 2


# ── built-in accounts (ADR 017) ──────────────────────────────────────────────
@pytest.fixture
def accounts_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    from imagebio.admin import accounts

    monkeypatch.setattr(accounts, "_COST", {"n": 2**14, "r": 8, "p": 1})
    (tmp_path / "data").mkdir()
    cfg = tmp_path / "imagebio.toml"
    cfg.write_text(
        '[server]\nhost = "0.0.0.0"\n[auth]\nmode = "accounts"\n'
        f'[live]\nstate_dir = "{tmp_path / "state"}"\n[[roots]]\nname = "lab"\npath = "{tmp_path / "data"}"\n'
    )
    return cfg


def typed(monkeypatch: pytest.MonkeyPatch, *lines: str) -> None:
    import io

    monkeypatch.setattr("sys.stdin", io.StringIO("".join(line + "\n" for line in lines)))


def account(cfg: Path, *args: str) -> int:
    return cli.main(["account", *args, "--config", str(cfg)])


def served(cfg: Path) -> Any:
    from fastapi.testclient import TestClient

    from imagebio.api.app import create_app
    from imagebio.core.config import Settings

    return TestClient(create_app(Settings.load(cfg)), base_url="http://localhost")


def sign_in(client: Any, user: str, password: str) -> Any:
    return client.post("/api/session", json={"user": user, "password": password})


def test_account_makes_the_first_administrator(
    accounts_config: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    typed(monkeypatch, "correct horse battery")
    assert account(accounts_config, "set", "Louis", "--admin", "--password-stdin") == 0
    assert "account louis (administrator): made" in capsys.readouterr().out
    kept = tmp_path / "state" / "accounts.json"
    assert kept.stat().st_mode & 0o777 == 0o600 and "correct horse" not in kept.read_text()
    with served(accounts_config) as client:
        assert sign_in(client, "louis", "correct horse battery").json() == {
            "user": "louis",
            "temporary": False,
        }
        me = client.get("/api/me").json()
        assert me["admin"] is True and [r["name"] for r in me["roots"]] == ["lab"]
        assert any("louis" in line["what"] for line in client.get("/api/admin/log").json()["entries"])
        # a server that runs sees what the command line does next, without a restart
        typed(monkeypatch, "given to marie for now")
        assert account(accounts_config, "set", "marie", "--temporary", "--password-stdin") == 0
        other = served(accounts_config)
        assert sign_in(other, "marie", "given to marie for now").json()["temporary"] is True
    assert account(accounts_config, "list") == 0
    out = capsys.readouterr().out
    assert "louis  administrator" in out and "marie  password to change at the first sign-in" in out
    assert "2 account(s)" in out and "correct horse" not in out


def test_account_set_ends_the_sessions_and_the_keys_and_remove_takes_all(
    accounts_config: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    typed(monkeypatch, "correct horse battery")
    assert account(accounts_config, "set", "louis", "--admin", "--password-stdin") == 0
    with served(accounts_config) as client:
        assert sign_in(client, "louis", "correct horse battery").status_code == 200
        key = client.post("/api/me/keys", json={"name": "script", "days": 7}).json()["key"]
        typed(monkeypatch, "another long password")
        assert account(accounts_config, "set", "louis", "--password-stdin") == 0
        assert "password changed, its sessions are closed" in capsys.readouterr().out
        client.app.state.accounts._looked_at = 0.0
        assert client.get("/api/me").status_code == 401
        fresh = served(accounts_config)
        assert fresh.get("/api/me", headers={"Authorization": f"Bearer {key}"}).status_code == 401
        assert sign_in(fresh, "louis", "another long password").json()["user"] == "louis"
        assert fresh.get("/api/me").json()["admin"] is True  # the role stays
    assert account(accounts_config, "remove", "louis") == 0
    assert account(accounts_config, "remove", "louis") == 2
    assert "no account named louis" in capsys.readouterr().err
    assert account(accounts_config, "list") == 0 and "0 account(s)" in capsys.readouterr().out


def test_account_refuses_what_would_not_work(
    accounts_config: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    for name, password, said in (
        ("louis", "short", "a password has 10 to 256 characters"),
        ("lou is", "correct horse battery", "a name has 1 to 64"),
        ("louis-dupont", "Louis-Dupont", "a password is not the name"),
    ):
        typed(monkeypatch, password)
        assert account(accounts_config, "set", name, "--password-stdin") == 2
        assert said in capsys.readouterr().err
    answers = iter(["correct horse battery", "correct horse batterx"])
    monkeypatch.setattr("getpass.getpass", lambda prompt: next(answers))
    assert account(accounts_config, "set", "louis") == 2  # typed twice, not the same
    assert "the two passwords differ" in capsys.readouterr().err
    assert not (tmp_path / "state" / "accounts.json").exists()
    proxy = tmp_path / "proxy.toml"
    proxy.write_text(f'[auth]\nmode = "proxy"\n[live]\nstate_dir = "{tmp_path / "state"}"\n')
    typed(monkeypatch, "correct horse battery")
    assert account(proxy, "set", "louis", "--password-stdin") == 2
    assert "auth.mode is not 'accounts'" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        cli.main(["account", "list"])  # which server? the configuration says


def test_account_is_run_as_the_account_of_the_server(
    accounts_config: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """Run as root, it would make files the server cannot read."""
    (tmp_path / "state").mkdir()
    monkeypatch.setattr("os.geteuid", lambda: (tmp_path / "state").stat().st_uid + 1)
    typed(monkeypatch, "correct horse battery")
    assert account(accounts_config, "set", "louis", "--admin", "--password-stdin") == 2
    assert "belongs to another account" in capsys.readouterr().err
    assert not (tmp_path / "state" / "accounts.json").exists()
    assert account(accounts_config, "list") == 0  # reading harms nothing


def test_serve_says_when_nobody_can_sign_in_yet(
    accounts_config: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: None)
    assert cli.main(["serve", "--config", str(accounts_config)]) == 0
    out = capsys.readouterr().out
    assert "auth: accounts" in out and "http://0.0.0.0:8000" in out
    assert f"imagebio account set NAME --admin --config {accounts_config}" in out
    typed(monkeypatch, "correct horse battery")
    assert account(accounts_config, "set", "louis", "--admin", "--password-stdin") == 0
    capsys.readouterr()
    assert cli.main(["serve", "--config", str(accounts_config)]) == 0
    assert "imagebio account set" not in capsys.readouterr().out


def test_serve_says_when_it_answers_under_its_address_only(
    accounts_config: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: None)
    assert cli.main(["serve", "--config", str(accounts_config)]) == 0
    out = capsys.readouterr().out  # reachable from the network, and no name given
    assert "server.allowed_hosts is not set" in out and "only answers under its address" in out
    alone = accounts_config.with_name("alone.toml")
    alone.write_text(accounts_config.read_text().replace('host = "0.0.0.0"', 'host = "127.0.0.1"'))
    assert cli.main(["serve", "--config", str(alone)]) == 0
    assert "allowed_hosts" not in capsys.readouterr().out  # this computer only: nothing to say
    named = accounts_config.with_name("named.toml")
    named.write_text(
        accounts_config.read_text().replace("[server]", '[server]\nallowed_hosts = ["imagebio.lab"]', 1)
    )
    assert cli.main(["serve", "--config", str(named)]) == 0
    assert "allowed_hosts is not set" not in capsys.readouterr().out


def test_with_its_own_accounts_the_server_believes_no_forwarded_header(
    accounts_config: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: calls.append(kw))
    assert cli.main(["serve", "--config", str(accounts_config)]) == 0
    assert calls[0]["proxy_headers"] is False
    (tmp_path / "data2").mkdir()
    proxy = tmp_path / "proxy.toml"
    proxy.write_text(
        f'[auth]\nmode = "proxy"\n[live]\nstate_dir = "{tmp_path / "s2"}"\n'
        f'[[roots]]\nname = "lab"\npath = "{tmp_path / "data2"}"\n'
    )
    assert cli.main(["serve", "--config", str(proxy)]) == 0
    assert calls[1]["proxy_headers"] is True  # behind its proxy, the proxy says who asked


# ── what a second, independent review found (of the code as rewritten) ───────
def test_account_says_when_it_made_the_state_directory(
    accounts_config: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """Typed as root on a fresh installation (sudo without -u), the command made the state
    directory for root, found that it belonged to whoever ran it, and said nothing: the server
    then could not use its own state."""
    typed(monkeypatch, "correct horse battery")
    assert account(accounts_config, "set", "louis", "--admin", "--password-stdin") == 0
    assert (
        "the state directory did not exist and was made for the account that ran" in capsys.readouterr().out
    )
    typed(monkeypatch, "another long password")
    assert account(accounts_config, "set", "louis", "--password-stdin") == 0
    assert "state directory" not in capsys.readouterr().out  # it was there: nothing to say


def test_account_says_when_the_state_directory_cannot_be_made(
    accounts_config: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    real = Path.mkdir

    def mkdir(self: Path, *args: Any, **kwargs: Any) -> None:
        if self == tmp_path / "state":
            raise PermissionError(13, "Permission denied", str(self))
        real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "mkdir", mkdir)
    typed(monkeypatch, "correct horse battery")
    assert account(accounts_config, "set", "louis", "--admin", "--password-stdin") == 2
    err = capsys.readouterr().err
    assert "cannot be made by this account" in err and str(tmp_path) not in err


def test_a_damaged_accounts_file_is_said_and_mended_on_the_command_line(
    accounts_config: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """A file cut short was "0 account(s)" for the list and "no account yet" for the server."""
    typed(monkeypatch, "correct horse battery")
    assert account(accounts_config, "set", "louis", "--admin", "--password-stdin") == 0
    kept = tmp_path / "state" / "accounts.json"
    kept.write_text(kept.read_text()[:40])
    damaged = kept.read_bytes()
    capsys.readouterr()
    assert account(accounts_config, "list") == 2
    assert "the accounts file cannot be used" in capsys.readouterr().err
    assert account(accounts_config, "remove", "louis") == 2
    assert "the accounts file cannot be used" in capsys.readouterr().err
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: None)
    assert cli.main(["serve", "--config", str(accounts_config)]) == 0
    out = capsys.readouterr().out
    assert "the accounts file cannot be used, nobody can sign in" in out and "no account yet" not in out
    assert kept.read_bytes() == damaged
    typed(monkeypatch, "another long password")
    assert account(accounts_config, "set", "louis", "--password-stdin") == 0
    assert "account louis (administrator): made" in capsys.readouterr().out  # the role was kept elsewhere
    aside = [p for p in (tmp_path / "state").iterdir() if p.name.startswith("accounts.json.unusable-")]
    assert len(aside) == 1 and aside[0].read_bytes() == damaged
    assert account(accounts_config, "list") == 0 and "1 account(s)" in capsys.readouterr().out
    with served(accounts_config) as client:
        assert sign_in(client, "louis", "another long password").status_code == 200


def test_account_set_reads_the_settings_once_the_password_is_typed(
    accounts_config: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """The settings were read before the question: an administrator who saved anything in the
    page while the password was being typed made the role fail ("changed meanwhile"), after
    the password had been set."""
    from imagebio.admin.store import SettingsStore
    from imagebio.core.config import Settings

    asked = []

    def getpass(prompt: str) -> str:
        if not asked:  # a server, while the person types
            server = SettingsStore(Settings.load(accounts_config))
            server.set_account("marie", ["cryoem"], False, by="root", version=server.version)
        asked.append(prompt)
        return "correct horse battery"

    monkeypatch.setattr("getpass.getpass", getpass)
    assert account(accounts_config, "set", "louis", "--admin") == 0
    assert "account louis (administrator): made" in capsys.readouterr().out and len(asked) == 2
    after = SettingsStore(Settings.load(accounts_config))
    assert after.is_admin("louis", frozenset()) and after.groups_of("marie") == frozenset({"cryoem"})


def test_a_key_made_before_the_command_line_gave_another_password_opens_nothing(
    accounts_config: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The command line revokes the keys, then changes the password; a server that runs looks
    at the accounts once a second, and until then a session of the account still made keys."""
    typed(monkeypatch, "correct horse battery")
    assert account(accounts_config, "set", "louis", "--admin", "--password-stdin") == 0
    with served(accounts_config) as client:
        assert sign_in(client, "louis", "correct horse battery").status_code == 200
        client.app.state.accounts._looked_at = float("inf")  # the second that follows, held open
        typed(monkeypatch, "another long password")
        assert account(accounts_config, "set", "louis", "--password-stdin") == 0
        made = client.post("/api/me/keys", json={"name": "script", "days": 7})
        assert made.status_code == 201  # the session is still believed, for a second
        reader = served(accounts_config)
        assert (
            reader.get("/api/me", headers={"Authorization": f"Bearer {made.json()['key']}"}).status_code
            == 401
        )
        client.app.state.accounts._looked_at = 0.0
        assert client.get("/api/me").status_code == 401
