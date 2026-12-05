import unittest
from unittest.mock import patch, MagicMock
from pathlib import Path
import sys
import os
import json
import subprocess

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import app as portal_app

class PanelUpdateFeatureTests(unittest.TestCase):
    def setUp(self):
        portal_app.app.config['TESTING'] = True
        self.client = portal_app.app.test_client()
        self.csrf_token = "test-panel-update-csrf-token"

    def _login(self, role="owner", permissions=None):
        if permissions is None:
            permissions = ["all"]
        user = portal_app.load_users().get('admin', {})
        with self.client.session_transaction() as sess:
            sess['logged_in'] = True
            sess['user'] = 'admin'
            sess['role'] = role
            sess['permissions'] = permissions
            sess['csrf_token'] = self.csrf_token
            sess['password_version'] = portal_app.session_password_version(user.get('password_hash'))

    def test_check_update_non_logged_in(self):
        res = self.client.get('/api/panel/update/check')
        self.assertIn(res.status_code, (401, 302))

    def test_check_update_non_admin_forbidden(self):
        mock_user = {
            "username": "moderator_user",
            "password_hash": "scrypt:dummy",
            "role": "moderator",
            "permissions": ["console", "parameters"],
            "status": "active"
        }
        mock_users = {"moderator_user": mock_user}

        with patch.object(portal_app, 'load_users', return_value=mock_users), \
             patch.object(portal_app, 'session_password_version', return_value="v1"):
            with self.client.session_transaction() as sess:
                sess['logged_in'] = True
                sess['user'] = "moderator_user"
                sess['role'] = "moderator"
                sess['permissions'] = ["console", "parameters"]
                sess['csrf_token'] = self.csrf_token
                sess['password_version'] = "v1"

            res1 = self.client.get('/api/panel/update/check')
            self.assertEqual(res1.status_code, 403)

            res2 = self.client.get('/api/system/update/check')
            self.assertEqual(res2.status_code, 403)

    def test_check_update_admin_allowed(self):
        self._login(role="owner", permissions=["all"])
        res = self.client.get('/api/panel/update/check?fetch=0')
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertTrue(data.get("success"))
        self.assertIn("current_commit", data)
        self.assertIn("current_branch", data)
        self.assertIn("latest_commit", data)
        self.assertIn("commits_behind", data)
        self.assertIn("update_available", data)

        res2 = self.client.get('/api/system/update/check?fetch=0')
        self.assertEqual(res2.status_code, 200)

    def test_check_update_mocked_pending_commits(self):
        self._login(role="owner", permissions=["all"])

        mock_info = {
            "success": True,
            "is_git_repo": True,
            "current_commit": "abc1234",
            "current_commit_full": "abc1234567890",
            "current_commit_date": "2026-11-08 12:00:00",
            "current_commit_msg": "Previous commit",
            "current_branch": "main",
            "latest_commit": "def5678",
            "latest_commit_full": "def5678901234",
            "latest_commit_date": "2026-11-08 13:00:00",
            "latest_commit_msg": "New upstream feature",
            "commits_behind": 1,
            "update_available": True,
            "remote_url": "https://github.com/open-fiestasmp/FiestaPanel",
            "changelog": [
                {
                    "hash": "def5678",
                    "author": "Fiesta Dev",
                    "message": "New upstream feature",
                    "date": "2026-11-08"
                }
            ],
            "last_checked": "2026-11-08 13:05:00 UTC",
            "error": None
        }

        with patch.object(portal_app, 'get_panel_git_info', return_value=mock_info):
            res = self.client.get('/api/panel/update/check')
            self.assertEqual(res.status_code, 200)
            data = res.get_json()
            self.assertTrue(data["update_available"])
            self.assertEqual(data["commits_behind"], 1)
            self.assertEqual(len(data["changelog"]), 1)
            self.assertEqual(data["changelog"][0]["hash"], "def5678")

    def test_apply_update_non_admin_forbidden(self):
        mock_user = {
            "username": "moderator_user",
            "password_hash": "scrypt:dummy",
            "role": "moderator",
            "permissions": ["console"],
            "status": "active"
        }
        mock_users = {"moderator_user": mock_user}

        with patch.object(portal_app, 'load_users', return_value=mock_users), \
             patch.object(portal_app, 'session_password_version', return_value="v1"):
            with self.client.session_transaction() as sess:
                sess['logged_in'] = True
                sess['user'] = "moderator_user"
                sess['role'] = "moderator"
                sess['permissions'] = ["console"]
                sess['csrf_token'] = self.csrf_token
                sess['password_version'] = "v1"

            res1 = self.client.post('/api/panel/update/apply', headers={"X-CSRF-Token": self.csrf_token})
            self.assertEqual(res1.status_code, 403)

            res2 = self.client.post('/api/system/update/apply', headers={"X-CSRF-Token": self.csrf_token})
            self.assertEqual(res2.status_code, 403)

    def test_apply_update_csrf_required(self):
        self._login(role="owner", permissions=["all"])
        res = self.client.post('/api/panel/update/apply')
        self.assertEqual(res.status_code, 403)
        self.assertIn("CSRF", res.get_json().get("error", ""))

    def test_apply_update_success(self):
        self._login(role="owner", permissions=["all"])
        with patch.object(portal_app, 'apply_panel_git_update', return_value=(True, "FiestaPanel updated successfully! Portal service is restarting...")):
            res = self.client.post('/api/panel/update/apply', headers={"X-CSRF-Token": self.csrf_token})
            self.assertEqual(res.status_code, 200)
            data = res.get_json()
            self.assertTrue(data.get("success"))
            self.assertIn("restarting", data.get("message", "").lower())

    def test_apply_update_git_failure_returns_500(self):
        self._login(role="owner", permissions=["all"])
        with patch.object(portal_app, 'apply_panel_git_update', return_value=(False, "Git pull failed: merge conflict in app.py")):
            res = self.client.post('/api/panel/update/apply', headers={"X-CSRF-Token": self.csrf_token})
            self.assertEqual(res.status_code, 500)
            data = res.get_json()
            self.assertFalse(data.get("success"))
            self.assertIn("Git pull failed", data.get("error", ""))

    def test_dashboard_admin_sees_update_view(self):
        self._login(role="owner", permissions=["all"])
        res = self.client.get('/')
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)
        self.assertIn("view-sys-update", html)
        self.assertIn("btn-panel-check-update", html)
        self.assertIn("btn-panel-apply-update", html)
        self.assertIn("FiestaPanel System Update", html)
        self.assertIn('id="tp-panel-update-banner"', html)
        self.assertIn('id="chk-dont-show-panel-update-again"', html)
        self.assertIn('id="chk-panel-notify-dashboard"', html)
        self.assertIn("togglePanelUpdateNotifications", html)

    def test_dashboard_non_admin_does_not_see_update_view(self):
        mock_user = {
            "username": "moderator_user",
            "password_hash": "scrypt:dummy",
            "role": "moderator",
            "permissions": ["console"],
            "status": "active"
        }
        mock_users = {"moderator_user": mock_user}

        with patch.object(portal_app, 'load_users', return_value=mock_users), \
             patch.object(portal_app, 'session_password_version', return_value="v1"):
            with self.client.session_transaction() as sess:
                sess['logged_in'] = True
                sess['user'] = "moderator_user"
                sess['role'] = "moderator"
                sess['permissions'] = ["console"]
                sess['csrf_token'] = self.csrf_token
                sess['password_version'] = "v1"

            res = self.client.get('/')
            self.assertEqual(res.status_code, 200)
            html = res.get_data(as_text=True)
            self.assertNotIn("id=\"view-sys-update\"", html)
            self.assertNotIn("btn-panel-apply-update", html)
            self.assertNotIn('id="tp-panel-update-banner"', html)
            self.assertNotIn('id="chk-dont-show-panel-update-again"', html)
            self.assertNotIn('id="chk-panel-notify-dashboard"', html)

    def test_panel_update_banner_dont_show_again_and_settings_toggle_js(self):
        self._login(role="owner", permissions=["all"])
        res = self.client.get('/')
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)

        start_marker = "// ── FiestaPanel In-Place System Update (Admin Only)"
        end_marker = "function confirmApplyPanelUpdate()"
        start_idx = html.index(start_marker)
        end_idx = html.index(end_marker)
        js_snippet = html[start_idx:end_idx]

        node_script = """
const vm = require('vm');
const assert = require('assert');

const storage = new Map();
const elements = {};
function makeEl(id, extra = {}) {
  const el = Object.assign({
    id,
    style: { display: '' },
    textContent: '',
    innerHTML: '',
    checked: false,
    disabled: false,
    className: ''
  }, extra);
  elements[id] = el;
  return el;
}

[
  'tp-panel-update-banner',
  'panel-update-banner-msg',
  'chk-dont-show-panel-update-again',
  'chk-panel-notify-dashboard',
  'panel-update-status-pill',
  'nav-update-pill',
  'panel-up-to-date-box',
  'panel-update-available-box',
  'panel-curr-commit',
  'panel-curr-branch',
  'panel-curr-date',
  'panel-curr-msg',
  'panel-remote-url',
  'sys-info-panel-commit',
  'panel-update-heading',
  'panel-commits-behind-badge',
  'panel-latest-commit',
  'panel-latest-date',
  'panel-latest-msg',
  'panel-changelog-list',
  'btn-panel-check-update',
  'panel-check-status-msg'
].forEach(id => makeEl(id));

const alerts = [];
const sandbox = {
  localStorage: {
    getItem: (k) => (storage.has(k) ? storage.get(k) : null),
    setItem: (k, v) => storage.set(k, String(v)),
    removeItem: (k) => storage.delete(k)
  },
  document: {
    getElementById: (id) => elements[id] || null
  },
  showBannerAlert: (msg) => alerts.push(msg),
  escapeHtml: (s) => String(s || ''),
  fetch: async () => ({
    ok: true,
    json: async () => ({
      update_available: true,
      commits_behind: 2,
      current_commit: 'abc1234',
      latest_commit: 'def5678',
      latest_commit_msg: 'Fix bug',
      changelog: []
    })
  })
};

vm.createContext(sandbox);
vm.runInContext(""" + json.dumps(js_snippet) + """, sandbox);

(async () => {
  // 1. Initial check shows banner and checks the settings checkbox
  await sandbox.checkPanelUpdate(true);
  assert.strictEqual(elements['tp-panel-update-banner'].style.display, 'block');
  assert.strictEqual(elements['chk-panel-notify-dashboard'].checked, true);

  // 2. Dismiss WITHOUT checking "Don't show again": hides for session only, settings remains checked
  elements['chk-dont-show-panel-update-again'].checked = false;
  sandbox.dismissPanelUpdateBanner();
  assert.strictEqual(elements['tp-panel-update-banner'].style.display, 'none');
  assert.strictEqual(storage.has('fiesta_hide_panel_update_reminder'), false);
  assert.strictEqual(elements['chk-panel-notify-dashboard'].checked, true);

  // Subsequent background check in same session does not re-pop dismissed banner
  await sandbox.checkPanelUpdate(true);
  assert.strictEqual(elements['tp-panel-update-banner'].style.display, 'none');

  // Re-enabling or simulating new session shows banner again
  sandbox.togglePanelUpdateNotifications(true);
  assert.strictEqual(elements['tp-panel-update-banner'].style.display, 'block');

  // 3. Dismiss WITH "Don't show again" checked: persists preference and unchecks settings
  elements['chk-dont-show-panel-update-again'].checked = true;
  sandbox.dismissPanelUpdateBanner();
  assert.strictEqual(elements['tp-panel-update-banner'].style.display, 'none');
  assert.strictEqual(storage.get('fiesta_hide_panel_update_reminder'), 'true');
  assert.strictEqual(elements['chk-panel-notify-dashboard'].checked, false);

  // Even if checkPanelUpdate runs again, banner stays hidden, while update-available box in sys-update stays visible
  await sandbox.checkPanelUpdate(true);
  assert.strictEqual(elements['tp-panel-update-banner'].style.display, 'none');
  assert.strictEqual(elements['panel-update-available-box'].style.display, 'block');
  assert.strictEqual(elements['chk-panel-notify-dashboard'].checked, false);

  // 4. Re-enabling from FiestaPanel Update settings clears flag, resets banner checkbox, and shows banner again
  sandbox.togglePanelUpdateNotifications(true);
  assert.strictEqual(storage.has('fiesta_hide_panel_update_reminder'), false);
  assert.strictEqual(elements['chk-dont-show-panel-update-again'].checked, false);
  assert.strictEqual(elements['tp-panel-update-banner'].style.display, 'block');

  // 5. Disabling directly from settings hides banner and persists preference
  sandbox.togglePanelUpdateNotifications(false);
  assert.strictEqual(storage.get('fiesta_hide_panel_update_reminder'), 'true');
  assert.strictEqual(elements['tp-panel-update-banner'].style.display, 'none');
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
"""
        proc = subprocess.run(
            ["node", "-e", node_script],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"Node JS check failed:\nSTDOUT:{proc.stdout}\nSTDERR:{proc.stderr}")

if __name__ == '__main__':
    unittest.main()
