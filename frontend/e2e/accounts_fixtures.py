"""The third test server, with built-in accounts (ADR 017), for e2e/signin.spec.ts:
python accounts_fixtures.py OUTPUT_DIR writes its own data root, its configuration
(``imagebio.toml``) and a state directory with a few accounts. Independent of the two others.

Every account has the password PASSWORD, but those of TEMPORARY, whose password is the one an
administrator would have given them (GIVEN). Each test signs in with an account of its own:
they do not undo one another."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import numpy as np
import tifffile

from imagebio.admin.accounts import AccountStore
from imagebio.admin.store import SettingsStore
from imagebio.core.config import Settings

PASSWORD = "correct horse battery"
GIVEN = "given by an administrator"
OWN = ("root", "alice", "bob", "erin", "frank", "hugo", "ines")
TEMPORARY = ("dora", "gaby")


def main(out: Path) -> None:
    out = out.resolve()
    shutil.rmtree(out, ignore_errors=True)  # no session nor counter left over from a previous run
    (out / "data" / "shared").mkdir(parents=True)
    (out / "cryo").mkdir()
    pixels = np.random.default_rng(5).integers(0, 4000, (64, 96), dtype=np.uint16)
    tifffile.imwrite(out / "data" / "shared" / "image.tif", pixels)
    tifffile.imwrite(out / "cryo" / "grid.tif", pixels)
    # "imagebio.test": the name the server is reached under "from another computer" in the tests
    (out / "imagebio.toml").write_text(
        '[server]\nallowed_hosts = ["imagebio.test"]\n\n'
        '[auth]\nmode = "accounts"\nadmins = ["root"]\n\n'
        f'[live]\nstate_dir = "{out / "state"}"\n\n'
        f'[[roots]]\nname = "lab"\npath = "{out / "data"}"\n\n'
        f'[[roots]]\nname = "cryo"\npath = "{out / "cryo"}"\ngroups = ["cryoem"]\n'
    )
    settings = Settings.load(out / "imagebio.toml")
    accounts = AccountStore(settings.live_state_dir)
    for name in OWN:
        accounts.set_password(name, PASSWORD, temporary=False)
    for name in TEMPORARY:
        accounts.set_password(name, GIVEN, temporary=True)
    store = SettingsStore(settings)
    store.set_account("alice", ["cryoem"], False, by="root", version=store.version)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
