import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from supabase_test_support import configure_test_database, reset_test_database


class AuthenticationApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.base, cls.engine = configure_test_database()
        from basket_app.database import get_db
        from basket_app.main import app

        cls.get_db = get_db
        cls.app = app

    @classmethod
    def tearDownClass(cls) -> None:
        reset_test_database(cls.engine, cls.base, create_schema=False)
        cls.engine.dispose()

    def setUp(self) -> None:
        reset_test_database(self.engine, self.base, create_schema=True)
        self.session_factory = sessionmaker(bind=self.engine, expire_on_commit=False)

        def override_get_db():
            session = self.session_factory()
            try:
                yield session
            finally:
                session.close()

        self.app.dependency_overrides[self.get_db] = override_get_db
        self.secret = patch.dict(os.environ, {"PAI_SECRET_KEY": "testing-only-secret-key-at-least-32-chars"})
        self.secret.start()
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self.client.close()
        self.app.dependency_overrides.clear()
        self.secret.stop()

    def _login(self, username, password="test-only-password"):
        response = self.client.post("/auth/login", data={"username": username, "password": password})
        self.assertEqual(response.status_code, 200)
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    def _account(self, username, *, admin=False):
        response = self.client.post("/auth/register", json={
            "username": username, "email": f"{username}@example.com", "password": "test-only-password",
        })
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["role"], "user")
        account_id = response.json()["id"]
        if admin:
            with self.engine.begin() as conn:
                conn.execute(text("UPDATE users SET role = 'admin' WHERE id = :id"), {"id": account_id})
        return account_id, self._login(username)

    def test_register_login_and_protected_basket_api(self) -> None:
        dashboard = self.client.get("/")
        self.assertEqual(dashboard.status_code, 200)
        self.assertIn("Basketly", dashboard.text)
        self.assertEqual(self.client.get("/static/app.css").status_code, 200)

        protected = self.client.get("/api/summary")
        self.assertEqual(protected.status_code, 401)

        registered = self.client.post(
            "/auth/register",
            json={
                "username": "basket_user",
                "email": "basket.user@example.com",
                "password": "secure-example-password",
            },
        )
        self.assertEqual(registered.status_code, 201)
        self.assertNotIn("password_hash", registered.json())

        duplicate = self.client.post(
            "/auth/register",
            json={
                "username": "basket_user",
                "email": "another@example.com",
                "password": "secure-example-password",
            },
        )
        self.assertEqual(duplicate.status_code, 409)

        invalid_login = self.client.post(
            "/auth/login",
            data={"username": "basket_user", "password": "wrong-password"},
        )
        self.assertEqual(invalid_login.status_code, 401)

        login = self.client.post(
            "/auth/login",
            data={"username": "basket_user", "password": "secure-example-password"},
        )
        self.assertEqual(login.status_code, 200)
        token = login.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        profile = self.client.get("/auth/me", headers=headers)
        self.assertEqual(profile.json()["username"], "basket_user")

        query = self.client.get("/api/queries/popular-items", headers=headers)
        self.assertEqual(query.status_code, 200)
        self.assertIn("SELECT", query.json()["sql"])

        rejected_query = self.client.get("/api/queries/drop-table", headers=headers)
        self.assertEqual(rejected_query.status_code, 404)

        _, headers = self._account("basket_admin", admin=True)

        added = self.client.post(
            "/api/purchases",
            headers=headers,
            json={
                "member_number": 7001,
                "purchase_date": "2015-03-01",
                "item_name": "whole milk",
                "quantity": 2,
            },
        )
        self.assertEqual(added.status_code, 201)
        records = self.client.get("/api/records?member_number=7001", headers=headers)
        self.assertEqual(records.json()[0]["quantity"], 2)
        item_id = records.json()[0]["item_id"]
        transaction_id = records.json()[0]["transaction_id"]

        updated = self.client.patch(
            f"/api/purchases/{transaction_id}/{item_id}",
            headers=headers,
            json={"quantity": 3},
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(
            self.client.get("/api/summary", headers=headers).json()["records"],
            3,
        )

        deleted = self.client.delete(
            f"/api/purchases/{transaction_id}/{item_id}", headers=headers
        )
        self.assertEqual(deleted.status_code, 204)
        self.assertEqual(
            self.client.get("/api/summary", headers=headers).json()["records"],
            0,
        )

    def test_registration_rejects_weak_password_and_malformed_username(self) -> None:
        response = self.client.post(
            "/auth/register",
            json={
                "username": "invalid name",
                "email": "person@example.com",
                "password": "short",
            },
        )
        self.assertEqual(response.status_code, 422)

    def test_invalid_requests_return_http_errors_without_mutating_baskets(self) -> None:
        account = {
            "username": "validation_user",
            "email": "validation@example.com",
            "password": "test-only-password",
        }
        self.assertEqual(self.client.post("/auth/register", json=account).status_code, 201)
        _, headers = self._account("validation_admin", admin=True)
        before = self.client.get("/api/summary", headers=headers).json()

        with tempfile.TemporaryDirectory() as directory:
            missing_csv = Path(directory) / "absent.csv"
            with patch("basket_app.api.DEFAULT_CSV", missing_csv):
                failed_import = self.client.post("/api/import", headers=headers)
        self.assertEqual(failed_import.status_code, 400)
        self.assertEqual(failed_import.json()["detail"], "The source dataset is unavailable.")

        dates = self.client.get(
            "/api/records", headers=headers,
            params={"start_date": "2015-02-01", "end_date": "2015-01-01"},
        )
        self.assertEqual(dates.status_code, 422)
        self.assertEqual(dates.json()["detail"], "start_date must be on or before end_date.")

        bad_purchase = self.client.post(
            "/api/purchases", headers=headers,
            json={"member_number": 7001, "purchase_date": "2015-03-01",
                  "item_name": "bread", "quantity": 0},
        )
        self.assertEqual(bad_purchase.status_code, 422)
        self.assertEqual(bad_purchase.json()["detail"][0]["loc"], ["body", "quantity"])

        missing_item = self.client.patch(
            "/api/purchases/123/456", headers=headers, json={"quantity": 1}
        )
        self.assertEqual(missing_item.status_code, 404)
        self.assertEqual(missing_item.json()["detail"], "The selected basket item was not found.")
        self.assertEqual(self.client.get("/api/summary", headers=headers).json(), before)

    def test_analyst_keeps_read_access_but_cannot_write_or_elevate(self) -> None:
        account_id, headers = self._account("analyst")
        self.assertEqual(self.client.get("/api/analytics/top-items?descending=false", headers=headers).status_code, 200)
        for method, path, body in (
            ("POST", "/api/import", None),
            ("POST", "/api/purchases", {"member_number": 1, "purchase_date": "2020-01-01", "item_name": "bread", "quantity": 1}),
            ("PATCH", "/api/purchases/1/1", {"quantity": 1}),
            ("DELETE", "/api/purchases/1/1", None),
            ("GET", "/auth/admin/users", None),
            ("GET", "/auth/admin/audit", None),
            ("POST", f"/auth/admin/users/{account_id}/actions", {"action": "unblock", "reason": "test reason"}),
        ):
            with self.subTest(method=method, path=path):
                self.assertEqual(self.client.request(method, path, headers=headers, json=body).status_code, 403)
        response = self.client.post("/auth/register", json={
            "username": "new_user", "email": "new@example.com", "password": "test-only-password", "role": "admin",
        })
        self.assertEqual(response.status_code, 422)

    def test_password_change_requires_current_password_and_revokes_old_sessions(self) -> None:
        _, headers = self._account("password_user")
        path = "/auth/me/password"
        wrong = self.client.put(path, headers=headers, json={
            "current_password": "incorrect", "new_password": "new-test-only-password",
        })
        self.assertEqual(wrong.status_code, 400)
        invalid = self.client.put(path, headers=headers, json={
            "current_password": "test-only-password", "new_password": "tiny-secret",
        })
        self.assertEqual(invalid.status_code, 422)
        self.assertNotIn("tiny-secret", invalid.text)
        self.assertEqual(self.client.put(path, headers=headers, json={
            "current_password": "test-only-password", "new_password": "new-test-only-password",
        }).status_code, 204)
        self.assertEqual(self.client.get("/auth/me", headers=headers).status_code, 401)
        denied = self.client.post("/auth/login", data={"username": "password_user", "password": "test-only-password"})
        self.assertEqual(denied.status_code, 401)
        self._login("password_user", "new-test-only-password")

    def test_admin_can_moderate_and_audit_without_targeting_admins(self) -> None:
        admin_id, admin = self._account("admin", admin=True)
        analyst_id, analyst = self._account("target")
        self.assertEqual(self.client.get("/auth/admin/users?search=target", headers=admin).json()[0]["id"], analyst_id)
        path = f"/auth/admin/users/{analyst_id}/actions"
        self.assertEqual(self.client.post(f"/auth/admin/users/{admin_id}/actions", headers=admin, json={
            "action": "block", "reason": "test isolation",
        }).status_code, 403)
        for action in ("block", "unblock", "revoke_sessions"):
            if action == "revoke_sessions":
                restored = self._login("target")
            response = self.client.post(path, headers=admin, json={"action": action, "reason": "test action"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["is_active"], action != "block")
            self.assertEqual(self.client.get("/api/summary", headers=analyst).status_code, 401)
            if action == "block":
                login = self.client.post("/auth/login", data={"username": "target", "password": "test-only-password"})
                self.assertEqual(login.status_code, 401)
        self.assertEqual(self.client.get("/auth/me", headers=restored).status_code, 401)
        events = self.client.get("/auth/admin/audit", headers=admin).json()
        self.assertEqual([event["action"] for event in events], ["revoke_sessions", "unblock", "block"])
        self.assertTrue(all(event["actor_id"] == admin_id and event["target_id"] == analyst_id for event in events))


AuthenticationApiTests = unittest.skipUnless(
    os.getenv("SUPABASE_TEST_DB_URL"),
    "Set SUPABASE_TEST_DB_URL to a dedicated Supabase test project.",
)(AuthenticationApiTests)


if __name__ == "__main__":
    unittest.main()
