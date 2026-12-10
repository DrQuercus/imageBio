"""Command line: ``imagebio serve``, ``info``, ``simulate``, ``backup``, ``restore`` and
``account`` (the built-in accounts: the first administrator is made here, ADR 017)."""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from imagebio import __version__
from imagebio.api.security import PROXY_SECRET_VARIABLE
from imagebio.core.config import AlertChannel, ConfigError, Settings, is_loopback_host
from imagebio.core.errors import ImageBioError
from imagebio.live.index import IndexVersionError, hold_state_dir


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="imagebio", description="imageBio backend")
    parser.add_argument("--version", action="version", version=f"imagebio {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="start the HTTP server")
    source = serve.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--config", metavar="FILE", help="TOML configuration file (data roots, proxy authentication)"
    )
    source.add_argument(
        "--local", metavar="DIR", nargs="+",
        help="standalone mode: serve these directories to this computer only, without authentication",
    )  # fmt: skip
    serve.add_argument(
        "--port", type=int, help="port to listen on (default: 8000, or the one of the configuration)"
    )
    serve.add_argument(
        "--ntfy", metavar="URL", help="with --local: an ntfy topic the Live mode may send alerts to"
    )
    serve.add_argument(
        "--webhook", metavar="URL", help="with --local: a webhook the Live mode may send alerts to"
    )

    info = sub.add_parser("info", help="print what a reader sees in a file (debugging)")
    info.add_argument("file", type=Path)

    simulate = sub.add_parser(
        "simulate",
        help="write an EPU-like session into a directory, as a microscope would (to try the Live mode)",
    )
    simulate.add_argument("directory", type=Path, help="where to write; created if missing")
    simulate.add_argument("--rate", type=float, default=600.0, help="exposures per hour (default: 600)")
    simulate.add_argument(
        "--count", type=int, default=0, help="stop after this many exposures (default: never)"
    )
    simulate.add_argument("--size", type=int, default=512, help="side of the images in pixels (default: 512)")
    simulate.add_argument("--seed", type=int, default=0)

    backup = sub.add_parser(
        "backup", help="copy the Live index and the configuration into a new dated directory"
    )
    backup.add_argument("destination", type=Path, help="directory that receives the backups")
    backup.add_argument(
        "--config", metavar="FILE", help="configuration of the server (default: its defaults)"
    )
    backup.add_argument(
        "--keep", type=int, metavar="N", help="then remove the oldest backups there, keeping N"
    )
    restore = sub.add_parser("restore", help="put the Live index of a backup back (server stopped)")
    restore.add_argument("source", type=Path, help="a directory written by 'imagebio backup'")
    restore.add_argument(
        "--config", metavar="FILE", help="configuration of the server (default: its defaults)"
    )
    restore.add_argument(
        "--settings",
        action="store_true",
        help="also put back the settings of the settings page (accounts, roots...): without it, "
        "groups and roles changed since the backup stay as they are",
    )
    restore.add_argument(
        "--force", action="store_true", help="replace the index that is there (it is kept aside)"
    )
    account = sub.add_parser(
        "account",
        help="with auth.mode = 'accounts': make an account or give it a password, remove one, list them",
    )
    actions = account.add_subparsers(dest="action", required=True)
    made = actions.add_parser("set", help="make an account, or give an existing one another password")
    made.add_argument("name")
    made.add_argument(
        "--admin", action="store_true", help="also make it an administrator (the settings page)"
    )
    made.add_argument(
        "--temporary",
        action="store_true",
        help="the password must be changed at the first sign-in (when it is given to somebody else)",
    )
    made.add_argument(
        "--password-stdin",
        action="store_true",
        help="read the password from the first line of the standard input instead of asking for it",
    )
    removed = actions.add_parser("remove", help="remove an account, its sessions and its personal keys")
    removed.add_argument("name")
    listed = actions.add_parser("list", help="list the accounts")
    for action in (made, removed, listed):
        action.add_argument("--config", metavar="FILE", required=True, help="configuration of the server")
    return parser


def _password(args: argparse.Namespace) -> str:
    if args.password_stdin:
        return sys.stdin.readline().rstrip("\r\n")
    import getpass

    first = getpass.getpass("Password: ")
    if getpass.getpass("Again: ") != first:
        raise ConfigError("the two passwords differ")
    return first


def _own_state(state: Path) -> bool:
    """Make sure what this command writes in the state directory will be the server's to read:
    the directory is the calling account's. True when the directory had to be made here: it
    then belongs to whoever runs the command (root, when sudo was typed without ``-u``), and
    the person is told, since the check that follows cannot tell."""
    made = not state.is_dir()
    if made:
        try:
            state.mkdir(parents=True, exist_ok=True)
        except OSError:
            raise ConfigError(
                "the state directory does not exist and cannot be made by this account: start "
                "the server once, or make it for the account of the server"
            ) from None
    if hasattr(os, "geteuid") and os.stat(state).st_uid != os.geteuid():
        # files made here would belong to this account, and the server could not read them
        raise ConfigError(
            "the state directory belongs to another account: run this command as the account "
            "of the server (for example: sudo -u imagebio imagebio account ...)"
        )
    return made


def _account(args: argparse.Namespace) -> int:
    """Accounts are changed in the files of the state directory, under the same locks as a
    server: one that runs sees the change within a second."""
    from imagebio.admin.accounts import AccountStore, AccountsUnavailableError, normal_name
    from imagebio.admin.keys import KeyStore
    from imagebio.admin.store import SettingsStore
    from imagebio.core.errors import ConflictError

    settings = Settings.load(args.config)
    if settings.auth_mode != "accounts":
        raise ConfigError("auth.mode is not 'accounts' in this configuration: it keeps no account")
    state = settings.live_state_dir
    accounts = AccountStore(state)
    if args.action == "list":
        rows = accounts.accounts()
        store = SettingsStore(settings)
        for row in rows:
            notes = [
                "administrator" if store.is_admin(row["name"], frozenset()) else "",
                "password to change at the first sign-in" if row["temporary"] else "",
            ]
            print("  ".join([row["name"], *[n for n in notes if n]]))
        print(f"{len(rows)} account(s)")
        return 0
    made_here = _own_state(state)
    name = normal_name(args.name)
    if name is None:
        accounts.check(args.name, "")  # says what a name is
        raise ConfigError("invalid name")
    keys = KeyStore(state)
    if args.action == "remove":
        revoked = keys.revoke_all(name)
        removed = accounts.remove(name)
        store = SettingsStore(settings)
        forgotten = store.forget_account(name, by="command line")
        if not removed and not revoked and not forgotten:
            raise ConfigError(f"no account named {name}")
        store.note("command line", f"compte {name} : supprimé")
        print(f"account {name} removed")
        return 0
    password = _password(args)
    accounts.check(name, password)
    try:
        existed = accounts.has(name)
    except AccountsUnavailableError:
        existed = False  # a file that is no file of accounts: this command starts another
    keys.revoke_all(name)  # first: a key must not outlive the password it was made under
    accounts.set_password(name, password, temporary=args.temporary)
    keys.revoke_all(name)  # and again: one made meanwhile, under the password that just went
    # read now, not before the question: a person takes their time to type a password twice,
    # and the settings may have changed meanwhile
    store = SettingsStore(settings)
    for again in (True, False):
        if not args.admin or store.is_admin(name, frozenset()):
            break
        try:
            store.set_account(
                name, sorted(store.groups_of(name)), True, by="command line", version=store.version
            )
        except ConflictError:  # a server changed a setting in between: look again, once
            if not again:
                raise
            store.refresh()
    store.note("command line", f"compte {name} : " + ("mot de passe donné" if existed else "compte créé"))
    role = " (administrator)" if store.is_admin(name, frozenset()) else ""
    print(f"account {name}{role}: " + ("password changed, its sessions are closed" if existed else "made"))
    if made_here:
        print(
            "note: the state directory did not exist and was made for the account that ran this "
            "command: the server must run as the same account to use it"
        )
    return 0


def server_options(settings: Settings) -> dict[str, Any]:
    """How uvicorn serves ``settings``. With built-in accounts nothing stands between the
    browsers and the server: what a request says of where it comes from (``X-Forwarded-For``,
    ``X-Forwarded-Proto``) is not believed, whoever sends it. Any program of this computer
    could otherwise make its attempts in the name of another address."""
    return {
        "host": settings.host,
        "port": settings.port,
        "log_level": "info",
        "server_header": False,
        "proxy_headers": settings.auth_mode != "accounts",
    }


def startup_notes(settings: Settings, accounts: Any, config: str | None) -> list[str]:
    """What the person who starts the server is told, with built-in accounts."""
    from imagebio.admin.accounts import AccountsUnavailableError

    if accounts is None:
        return []
    notes = []
    try:
        nobody = not accounts.accounts()
    except AccountsUnavailableError:
        notes.append(
            "the accounts file cannot be used, nobody can sign in: give an account its password "
            "again and the file is made anew (the old one is kept beside it)\n"
            "    imagebio account set NAME --admin" + (f" --config {config}" if config else "")
        )
    else:
        if nobody:
            notes.append(
                "no account yet, nobody can sign in: make the first one with\n"
                "    imagebio account set NAME --admin" + (f" --config {config}" if config else "")
            )
    if not is_loopback_host(settings.host) and not settings.allowed_hosts:
        notes.append(
            "server.allowed_hosts is not set: this server only answers under its address (such "
            f"as http://192.168.1.20:{settings.port}), not under a name. Give the names people "
            "type to reach it and it answers under those, and those only."
        )
    return notes


def _settings(args: argparse.Namespace) -> Settings:
    if args.config:
        if args.ntfy or args.webhook:
            raise ConfigError(
                "--ntfy and --webhook go with --local; with --config, declare [[alerts.channels]]"
            )
        settings = Settings.load(args.config)
        if args.port is not None:
            from dataclasses import replace

            settings = replace(settings, port=args.port)
        return settings
    for directory in args.local:
        if not Path(directory).expanduser().is_dir():
            raise ConfigError(f"not a directory: {directory}")
    channels = [
        AlertChannel(kind, kind, url)  # type: ignore[arg-type]
        for kind, url in (("ntfy", args.ntfy), ("webhook", args.webhook))
        if url
    ]
    overrides: dict[str, object] = {"alert_channels": tuple(channels)}
    if args.port is not None:
        overrides["port"] = args.port
    return Settings.local(args.local, **overrides)


def _simulate(args: argparse.Namespace) -> int:
    """Run the simulated microscope against the real clock until interrupted."""
    import time

    from imagebio.live.simulator import MicroscopeSim, SimSettings

    if not 1 <= args.rate <= 36000 or not 16 <= args.size <= 4096 or args.count < 0:
        print("imagebio: --rate must be 1 to 36000, --size 16 to 4096, --count 0 or more", file=sys.stderr)
        return 2
    sim = MicroscopeSim(
        args.directory, SimSettings(rate_per_hour=args.rate, shape=(args.size, args.size), seed=args.seed)
    )
    print(f"simulated microscope: {args.rate:g} exposures per hour into {args.directory} (Ctrl-C to stop)")
    shown = 0
    try:
        while True:
            sim.step(time.time())
            if args.count and len(sim.exposures) >= args.count:
                sim.stop()
                if not sim.busy:
                    break
            if len(sim.exposures) != shown:
                shown = len(sim.exposures)
                print(f"  exposure {shown}: {sim.exposures[-1]}")
            time.sleep(0.2)
    except KeyboardInterrupt:
        pass
    print(f"{len(sim.exposures)} exposures started, {len(sim.partial())} file(s) left unfinished")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "simulate":
        return _simulate(args)
    try:
        if args.command == "account":
            return _account(args)
        if args.command in ("backup", "restore"):
            from imagebio.live import backup as backups

            configured = Settings.load(args.config) if args.config else Settings()
            if args.command == "backup":
                made = backups.backup(
                    configured, args.destination, Path(args.config) if args.config else None
                )
                print(f"backup written to {made}")
                if args.keep is not None:
                    removed = backups.prune(args.destination, args.keep)
                    print(f"{len(removed)} older backup(s) removed")
            else:
                manifest = backups.restore(
                    configured, args.source, force=args.force, with_settings=args.settings
                )
                restored = manifest["restored"]
                done = []
                if restored["index"]:
                    done.append(f"the Live index ({manifest['index']['watches']} watch(es))")
                if restored["settings"]:
                    done.append("the settings of the settings page")
                print(f"backup of {manifest['created']}: restored {' and '.join(done)}; start the server")
                if manifest.get("settings") and not restored["settings"]:
                    print("its settings page was not restored (add --settings to put it back too)")
            return 0
        if args.command == "info":
            from imagebio.io.registry import open_dataset

            with open_dataset(args.file) as dataset:
                print(json.dumps(dataset.info.to_json(), indent=2, ensure_ascii=False))
            return 0
        settings = _settings(args)
        from imagebio.api.app import create_app

        app = create_app(settings)
        app.state.live.check()
        # held as long as the server runs: a restore waits for it to stop, settings included
        settings.live_state_dir.mkdir(parents=True, exist_ok=True)
        state_lock = hold_state_dir(settings.live_state_dir)
    except (ConfigError, ImageBioError, IndexVersionError) as e:
        print(f"imagebio: {e}", file=sys.stderr)
        return 2
    except sqlite3.DatabaseError as e:
        print(
            f"imagebio: the Live index cannot be opened ({e}): if another server is not using it, "
            "restore a backup (imagebio restore ... --force)",
            file=sys.stderr,
        )
        return 2

    import uvicorn

    roots = ", ".join(r.name for r in app.state.store.effective.roots) or "none"
    auth: str = settings.auth_mode
    if auth == "proxy":  # whether anybody who reaches the port is believed, or only the proxy
        auth += " with" if os.environ.get(PROXY_SECRET_VARIABLE) else " without"
        auth += " a shared secret"
    print(f"imageBio {__version__} on http://{settings.host}:{settings.port}  (auth: {auth}; roots: {roots})")
    for note in startup_notes(settings, app.state.accounts, args.config):
        print(f"imagebio: {note}")
    uvicorn.run(app, **server_options(settings))
    if state_lock is not None:
        state_lock.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
