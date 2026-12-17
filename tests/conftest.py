"""Set up disposable panel state before any test imports the application."""
import json
import os
from pathlib import Path
import shutil
import tempfile
from unittest.mock import patch


def pytest_configure(config):
    temp = tempfile.TemporaryDirectory(prefix="fiestapanel-test-")
    config.add_cleanup(temp.cleanup)
    root = Path(temp.name)
    server = root / "server"
    server.mkdir()
    backups = root / "backups"
    backups.mkdir()
    (root / "config.json").write_text(json.dumps({
        "server_dir": str(server), "backup_dir": str(backups),
        "service_name": root.name, "screen_session": root.name, "autostart": False,
    }))
    (root / "users.json").write_text(json.dumps({"admin": {
        "username": "admin", "status": "active", "role": "owner",
        "permissions": ["all"], "password_hash": "test-session-only",
    }}))
    shutil.copyfile(Path(__file__).resolve().parents[1] / "branding.json", root / "branding.json")
    env = patch.dict(os.environ, FIESTA_DATA_DIR=str(root), FIESTA_SERVER_DIR=str(server),
                     FIESTA_BACKUP_DIR=str(backups), FIESTA_SERVICE_NAME=root.name,
                     FIESTA_SCREEN_SESSION=root.name, FIESTA_MC_VERSION_LOCK="",
                     FIESTA_PROTECT_SERVER_JAR="")
    env.start()
    config.add_cleanup(env.stop)
