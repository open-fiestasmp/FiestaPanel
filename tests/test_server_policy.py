import io
import json
import os
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import app as panel
from server_policy import backend_identity, compatible_plugin, ping_versions, replacement_error
from verified_backup import verify_archive, write_backup


class ServerPolicyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.server = self.root / "server"
        self.server.mkdir()
        self.jar = self.server / "server.jar"
        self.jar.write_bytes(b"fixture")
        self.meta = self.server / "installed_software.json"
        self.meta.write_text(json.dumps(dict(software="Purpur", version="1.21.4", build="Build #2568")))
        self.log = self.server / "logs" / "latest.log"
        self.log.parent.mkdir()
        self.log.write_text("[04:51:40] [ServerMain/INFO]: [bootstrap] Loading Paper "
                            "1.21.11-DEV-HEAD@c5eb079 (1970-01-01T00:00:00Z) for Minecraft 1.21.11\n")
        self.enterContext(patch.dict(os.environ, FIESTA_PROTECT_SERVER_JAR="", FIESTA_MC_VERSION_LOCK=""))
        self.enterContext(patch.object(panel, "_local_backup_status", {}))
        self.enterContext(patch.object(panel, "SERVER_DIR", str(self.server)))
        user = dict(status="active", role="owner", permissions=["all"], password_hash="fixture")
        self.enterContext(patch.object(panel, "load_users", return_value={"admin": user}))
        self.client = panel.app.test_client()
        with self.client.session_transaction() as session:
            session.update(logged_in=True, user="admin", csrf_token="fixture",
                           password_version=panel.session_password_version("fixture"))

    def post(self, route, **body):
        return self.client.post("/api/" + route, json=body, headers={"X-CSRF-Token": "fixture"})

    def test_startup_wins_without_writing_server_metadata(self):
        before = self.meta.read_bytes()
        with patch.object(panel.server_runner, "load_runtime_config", return_value={}), \
                patch.object(panel, "detect_java_version_str", return_value="Java 25"):
            info = self.client.get("/api/software/info").get_json()["info"]
        self.assertEqual((info["software"], info["version"], info["build"]),
                         ("Paper", "1.21.11", "1.21.11-DEV-HEAD@c5eb079"))
        self.assertTrue(info["protected"])
        self.assertEqual(info["version_lock"], "1.21.11")
        self.assertEqual(self.meta.read_bytes(), before)
        self.assertEqual(panel.get_installed_mc_version(), "1.21.11")
        self.assertEqual(panel.detect_addon_context()["software"], "Paper")

    def test_protection_before_any_server_or_provider_action(self):
        with patch.object(panel, "server_runner") as runner, patch.object(panel, "send_mc_command") as command, \
                patch("urllib.request.urlopen") as fetch, patch.object(panel, "resolve_software_download") as resolve:
            for route in ["software/install", "software/rollback", "modpacks/install"]:
                response = self.post(route, software="paper", version="1.21.11", clean_install=True)
                self.assertEqual(response.status_code, 423, route)
            update = self.client.get("/api/software/check-update").get_json()
            self.assertFalse(update["has_update"])
            self.assertEqual(update["current_software"], "Paper")
            self.assertEqual(self.client.get("/api/software/versions").get_json()["versions"], [])
            self.assertEqual(self.client.get("/api/software/latest").get_json()["latest_version"], "1.21.11")
            self.assertFalse(runner.mock_calls)
            command.assert_not_called()
            fetch.assert_not_called()
            resolve.assert_not_called()

    def test_explicit_lock_and_stale_boot(self):
        os.utime(self.log, (1, 1))
        os.environ["FIESTA_MC_VERSION_LOCK"] = "1.21.11"
        with zipfile.ZipFile(self.jar, "w") as archive:
            archive.writestr("version.json", '{"id":"1.21.11"}')
        os.utime(self.meta, (self.jar.stat().st_mtime + 1,) * 2)
        identity = backend_identity(self.server)
        self.assertFalse(identity["protected"])
        self.assertEqual(identity["version"], "1.21.11")
        self.assertIsNone(replacement_error(identity, "1.21.11", "paper"))
        for version in ("latest", "26.1", "1.21.1"):
            self.assertEqual(self.post("software/install", software="paper", version=version).status_code, 423)
        self.assertEqual(self.post("software/rollback").status_code, 423)
        os.environ["FIESTA_PROTECT_SERVER_JAR"] = "1"
        self.assertEqual(self.post("software/install", software="paper", version="1.21.11").status_code, 423)

    def test_rotated_log_does_not_reenable_stale_purpur_updates(self):
        self.log.unlink()
        os.utime(self.meta, (1, 1))
        self.assertTrue(backend_identity(self.server)["protected"])
        self.assertEqual(self.post("plugin/install_online", project_id="example").status_code, 422)
        self.assertEqual(self.post("software/install", software="purpur", version="1.21.11").status_code, 423)
        self.assertFalse(self.client.get("/api/software/check-update").get_json()["has_update"])

    def test_proxy_protocol_is_separate(self):
        identity = backend_identity(self.server)
        result = ping_versions(identity, "Velocity 1.7.2-26.3")
        self.assertEqual(result, {"version": "Paper 1.21.11", "proxy_version": "Velocity 1.7.2-26.3"})
        self.assertIsNone(ping_versions(identity, "Paper 1.21.11")["proxy_version"])

    def test_filter_and_revalidate_cached_download(self):
        releases = [
            dict(id="a", game_versions=["26.1"], loaders=["paper"]),
            dict(id="b", game_versions=["1.21.11"], loaders=["velocity"]),
            dict(id="c", game_versions=["1.21.11"], loaders=["paper"]),
        ]
        with patch("urllib.request.urlopen", return_value=io.BytesIO(json.dumps(releases).encode())):
            response = self.client.get("/api/plugins/project-versions?project_id=example")
            self.assertEqual([r["id"] for r in response.get_json()["versions"]], ["c"])
        with patch("urllib.request.urlopen", return_value=io.BytesIO(json.dumps(releases[0]).encode())) as fetch:
            result = self.post("plugin/install_online", project_id="example", version_id="a",
                               download_url="https://example.org/file.jar", overwrite=True)
            self.assertEqual(result.status_code, 422)
            self.assertEqual(fetch.call_count, 1)
        self.assertFalse(compatible_plugin({"gameVersions": ["1.21.11", "Fabric"]}, "1.21.11"))
        self.assertTrue(compatible_plugin({"gameVersions": ["1.21.11", "Bukkit"]}, "1.21.11"))

    def test_verified_backup_and_corruption(self):
        target = self.server / "snapshots" / "world.tar.gz"
        write_backup(self.server, target)
        with tarfile.open(target) as archive:
            self.assertEqual(archive.extractfile("server/server.jar").read(), b"fixture")
            self.assertFalse(any("snapshots" in name for name in archive.getnames()))
        target.write_bytes(target.read_bytes()[:-5])
        with self.assertRaises((EOFError, OSError, tarfile.TarError)):
            verify_archive(target)

    def test_verification_failure_preserves_previous_backup_and_skips_sync(self):
        target = self.root / "world.tar.gz"
        target.write_bytes(b"previous")
        with patch.object(panel.server_runner, "is_running", return_value=False), \
                patch("verified_backup.verify_archive", side_effect=ValueError("corrupt")), \
                patch.object(panel, "cloud_backup_mgr") as cloud:
            with self.assertRaises(ValueError):
                panel.create_panel_backup(target)
            cloud.start_async_upload.assert_not_called()
            self.assertIn("failed", panel._local_backup_status["message"])
        self.assertEqual(target.read_bytes(), b"previous")
        self.assertEqual(list(self.root.glob("*.partial")), [])

    def test_online_backup_waits_for_new_save_confirmation(self):
        target = self.root / "backup.tar.gz"

        def confirm(command):
            with self.log.open("a") as log:
                log.write("[01:02:03] [Server thread/INFO]: Saved the game\n")
            return True, "sent"

        with patch.object(panel.server_runner, "is_running", return_value=True), \
                patch.object(panel, "send_mc_command", side_effect=confirm) as send, \
                patch.object(panel, "cloud_backup_mgr") as cloud:
            cloud.load_config.return_value = {"enabled": True}
            panel.create_panel_backup(target)
            send.assert_called_once_with("save-all flush")
            cloud.start_async_upload.assert_called_once_with(target)
            self.assertIn("Verified", panel._local_backup_status["message"])
            verify_archive(target)

        # The previous confirmation must not count for the next request.
        with patch.object(panel.server_runner, "is_running", return_value=True), \
                patch.object(panel, "send_mc_command", return_value=(True, "sent")), \
                patch.object(panel.time, "monotonic", side_effect=[0, 61]):
            with self.assertRaisesRegex(RuntimeError, "not confirmed"):
                panel.create_panel_backup(target)

    def test_flush_failure_aborts_without_changing_autosave(self):
        target = self.root / "world.tar.gz"
        with patch.object(panel.server_runner, "is_running", return_value=True), \
                patch.object(panel, "send_mc_command", return_value=(False, "offline")) as send:
            with self.assertRaises(RuntimeError):
                panel.create_panel_backup(target)
            send.assert_called_once_with("save-all flush")
        self.assertFalse(target.exists())
