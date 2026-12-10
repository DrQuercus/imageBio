"""The files of deploy/ are examples people copy: they must stay in step with the program."""

from __future__ import annotations

import re
import shlex
from pathlib import Path

import pytest

from imagebio.admin.keys import PREFIX as KEY_PREFIX
from imagebio.api.cli import build_parser
from imagebio.api.metrics import TOKEN_VARIABLE
from imagebio.api.security import PROXY_SECRET_HEADER, PROXY_SECRET_VARIABLE
from imagebio.core.config import Settings

DEPLOY = Path(__file__).resolve().parents[3] / "deploy"
pytestmark = pytest.mark.skipif(not DEPLOY.is_dir(), reason="deploy/ is not part of this checkout")


def test_the_configurations_shipped_are_accepted() -> None:
    in_container = Settings.load(DEPLOY / "compose/imagebio.proxy.toml")
    # the container listens on its own network: only possible behind the proxy, and said so
    assert (in_container.host, in_container.auth_mode, in_container.trust_network) == (
        "0.0.0.0",
        "proxy",
        True,
    )
    assert in_container.state_dir == Path("/var/lib/imagebio") and in_container.metrics
    assert [(r.name, str(r.path)) for r in in_container.roots] == [("microscope", "/data/microscope")]

    on_the_host = Settings.load(DEPLOY / "systemd/imagebio.proxy.toml")
    assert (on_the_host.host, on_the_host.auth_mode, on_the_host.trust_network) == (
        "127.0.0.1",
        "proxy",
        False,
    )
    assert on_the_host.allowed_hosts == {"imagebio.lab.example"} and on_the_host.state_dir == Path(
        "/var/lib/imagebio"
    )
    for settings in (in_container, on_the_host):
        assert settings.user_header == "X-Forwarded-User"  # what the Caddy files send


def test_the_simple_installation_is_imagebio_alone_with_its_own_accounts() -> None:
    """What somebody gets by following the first lines of the instructions: plain http, no
    proxy, the accounts and the sign-in page of imageBio (ADR 017). Nothing of it may quietly
    turn into a server that believes a header."""
    for name, roots in (
        ("compose/imagebio.toml", [("microscope", "/data/microscope")]),
        ("systemd/imagebio.toml", [("microscope", "/srv/microscope")]),
    ):
        alone = Settings.load(DEPLOY / name)
        # reachable from the network, and nobody is believed on the word of a network
        assert (alone.host, alone.auth_mode, alone.trust_network) == ("0.0.0.0", "accounts", False), name
        assert alone.state_dir == Path("/var/lib/imagebio") and alone.metrics, name
        assert [(r.name, str(r.path)) for r in alone.roots] == roots, name
        assert not alone.admins, name  # the first administrator is made on the command line
    assert Settings.load(DEPLOY / "systemd/imagebio.toml").allowed_hosts == {"imagebio.lab.example"}

    stack = (DEPLOY / "compose/docker-compose.yml").read_text()
    services = re.findall(r"^  (\w[\w-]*):$", stack, re.M)
    assert services == ["imagebio"], services  # no proxy, nothing else
    assert '"${IMAGEBIO_HTTP_PORT:-80}:8000"' in stack  # the port of imagebio.toml, published
    assert "./imagebio.toml:/etc/imagebio/imagebio.toml:ro" in stack
    assert PROXY_SECRET_VARIABLE not in stack  # there is no proxy to present it
    for hardening in ("read_only: true", "cap_drop: [ALL]", "no-new-privileges:true", "init: true"):
        assert hardening in stack, hardening
    # the https stack mounts the other configuration under the same name
    behind = (DEPLOY / "compose/docker-compose.caddy.yml").read_text()
    assert "./imagebio.proxy.toml:/etc/imagebio/imagebio.toml:ro" in behind
    assert re.findall(r"^  (\w[\w-]*):$", behind, re.M)[:2] == ["caddy", "imagebio"]


def test_the_account_commands_written_in_the_examples_are_commands_of_the_program() -> None:
    """The line that makes the first account is typed once, by somebody who has nothing else
    to go by: it must be a command the program takes."""
    parser = build_parser()
    for name in ("compose/docker-compose.yml", "compose/imagebio.toml", "systemd/imagebio.toml"):
        commands = [
            line[line.index("imagebio account ") + len("imagebio ") :]
            for line in (DEPLOY / name).read_text().splitlines()
            if "imagebio account " in line
        ]
        assert len(commands) == 1, name  # each example gives the command, once
        args = parser.parse_args(shlex.split(commands[0]))  # exits on what the program does not know
        # the first account must be an administrator: nobody else could make the others
        assert (args.command, args.action, args.admin) == ("account", "set", True), name
        assert args.config == "/etc/imagebio/imagebio.toml" and not args.temporary, name


def test_the_example_of_external_programs_is_a_valid_declaration() -> None:
    declared = Settings.load(DEPLOY / "processing.example.toml").processing
    assert declared is not None and declared.slots == 1
    assert declared.motion is not None and declared.ctf is not None
    assert declared.motion.parser == "motion-star" and set(declared.motion.formats) == {"tiff", "eer"}
    assert declared.motion.timeout_s == 600 and declared.ctf.timeout_s == 120
    assert declared.ctf.stdin[0] == "{image}" and len(declared.ctf.stdin) == 17


def test_every_variable_of_the_stack_is_explained_in_the_example() -> None:
    explained = set(
        re.findall(r"^#? ?([A-Z][A-Z0-9_]+)=", (DEPLOY / "compose/env.example").read_text(), re.M)
    )
    used: set[str] = set()
    for name in (
        "docker-compose.yml",
        "docker-compose.caddy.yml",
        "docker-compose.sso.yml",
        "caddy/Caddyfile",
        "caddy/Caddyfile.sso",
    ):
        text = (DEPLOY / "compose" / name).read_text()
        used |= set(re.findall(r"\$\{([A-Z][A-Z0-9_]+)", text)) | set(
            re.findall(r"\{\$([A-Z][A-Z0-9_]+)", text)
        )
    assert used and used <= explained, sorted(used - explained)
    # the names the program reads are the names the files give
    assert {PROXY_SECRET_VARIABLE, TOKEN_VARIABLE} <= used


def test_every_proxy_presents_the_secret_and_replaces_the_identity() -> None:
    for name in ("compose/caddy/Caddyfile", "compose/caddy/Caddyfile.sso", "systemd/Caddyfile"):
        text = (DEPLOY / name).read_text()
        assert f"header_up {PROXY_SECRET_HEADER} {{${PROXY_SECRET_VARIABLE}}}" in text, name
        assert re.search(r"handle /metrics \{\s+respond 404", text), name  # never through the proxy
    for name in ("compose/caddy/Caddyfile", "systemd/Caddyfile"):  # where Caddy itself authenticates
        text = (DEPLOY / name).read_text()
        assert (
            "header_up X-Forwarded-User {http.auth.user.id}" in text
            and "header_up -X-Forwarded-Groups" in text
        )
    for unit in ("imagebio.service", "imagebio-backup.service"):
        text = (DEPLOY / "systemd" / unit).read_text()
        assert "ExecStart=/opt/imagebio/venv/bin/imagebio " in text and "User=imagebio" in text
        assert "--config /etc/imagebio/imagebio.toml" in text


def test_every_proxy_lets_a_personal_key_through_without_an_identity() -> None:
    """A key (ADR 015) skips the password but not the proxy secret, and whatever identity the
    client sent beside it is removed: imageBio, which refuses a key with an identity, never
    has to choose."""
    for name in ("compose/caddy/Caddyfile", "compose/caddy/Caddyfile.sso", "systemd/Caddyfile"):
        text = (DEPLOY / name).read_text()
        # a key passes only on the API: the pages are for people who signed in
        found = re.search(
            r'@key \{\n\t\theader Authorization "Bearer (\w+)\*"\n\t\tpath /api/\*\n\t\}\n'
            r"\thandle @key \{(.*?)\n\t\}",
            text,
            re.S,
        )
        assert found, name
        assert found.group(1) == KEY_PREFIX, name
        block = found.group(2)
        assert "basic_auth" not in block and "oauth2-proxy" not in block, name
        assert "header_up -X-Forwarded-User" in block and "header_up -X-Forwarded-Groups" in block, name
        assert f"header_up {PROXY_SECRET_HEADER} {{${PROXY_SECRET_VARIABLE}}}" in block, name
        # before the catch-all, after /metrics
        assert text.index("handle /metrics") < found.start() < text.rindex("\thandle {"), name
