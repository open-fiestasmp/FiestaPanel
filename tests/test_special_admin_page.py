#!/usr/bin/env python3
"""
Tests for FiestaPanel Special Admin-Locked Page & Studio Isolation
"""
import os
import unittest
from unittest.mock import patch
from pathlib import Path
import app as portal_app

class TestSpecialAdminPage(unittest.TestCase):
    def setUp(self):
        portal_app.app.config["TESTING"] = True
        portal_app.app.config["WTF_CSRF_ENABLED"] = False
        self.client = portal_app.app.test_client()
        self.csrf_token = "test_csrf_token"

    def _login(self, role="owner", permissions=None):
        if permissions is None:
            permissions = ["all"]
        user = portal_app.load_users().get("admin", {})
        with self.client.session_transaction() as sess:
            sess["logged_in"] = True
            sess["user"] = "admin"
            sess["role"] = role
            sess["permissions"] = permissions
            sess["csrf_token"] = self.csrf_token
            sess["password_version"] = portal_app.session_password_version(user.get("password_hash"))

    def test_unauthenticated_redirects_to_login(self):
        for route in ("/admin", "/admin/studios", "/admin/special"):
            res = self.client.get(route, follow_redirects=False)
            self.assertEqual(res.status_code, 302, f"Failed on route {route}")
            self.assertIn("/login", res.headers.get("Location", ""))

    @patch("app.load_users")
    def test_non_admin_forbidden(self, mock_users):
        dummy_hash = "scrypt:dummy_hash_for_moderator"
        mock_users.return_value = {
            "moderator_user": {
                "username": "moderator_user",
                "password_hash": dummy_hash,
                "role": "moderator",
                "permissions": ["console"],
                "status": "active"
            }
        }
        with self.client.session_transaction() as sess:
            sess["logged_in"] = True
            sess["user"] = "moderator_user"
            sess["role"] = "moderator"
            sess["permissions"] = ["console"]
            sess["csrf_token"] = self.csrf_token
            sess["password_version"] = portal_app.session_password_version(dummy_hash)

        for route in ("/admin", "/admin/studios", "/admin/special"):
            res = self.client.get(route)
            self.assertEqual(res.status_code, 403, f"Non-admin should get 403 on {route}")
            self.assertIn("Access Denied", res.get_data(as_text=True))

    def test_admin_access_allowed(self):
        self._login(role="owner", permissions=["all"])
        for route in ("/admin", "/admin/studios", "/admin/special"):
            res = self.client.get(route)
            self.assertEqual(res.status_code, 200, f"Admin should get 200 on {route}")
            html = res.get_data(as_text=True)
            self.assertIn("/admin/addons-publisher", html)
            self.assertIn("/admin/news-studio", html)
            self.assertIn("Fiesta Studio", html)
            self.assertIn("Website News Studio", html)
            self.assertIn("&#10022;", html)  # star icon
            self.assertIn("&#9998;", html)   # pencil icon
            self.assertIn("Admin-Locked", html)

    def test_dashboard_does_not_contain_studio_links(self):
        dash_path = Path(portal_app.BASE_DIR) / "templates" / "dashboard.html"
        self.assertTrue(dash_path.exists())
        with open(dash_path, "r", encoding="utf-8") as f:
            dash_html = f.read()

        self.assertNotIn("/admin/addons-publisher", dash_html)
        self.assertNotIn("/admin/news-studio", dash_html)
        self.assertNotIn("Fiesta Studio &#8599;", dash_html)
        self.assertNotIn("News Studio &#8599;", dash_html)

    def test_default_host_is_all_interfaces(self):
        cfg = portal_app.load_server_config()
        self.assertEqual(cfg.get("host"), "0.0.0.0")

if __name__ == "__main__":
    unittest.main()
