import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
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
        login = self.client.post("/auth/login", data=account)
        self.assertEqual(login.status_code, 200)
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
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


AuthenticationApiTests = unittest.skipUnless(
    os.getenv("SUPABASE_TEST_DB_URL"),
    "Set SUPABASE_TEST_DB_URL to a dedicated Supabase test project.",
)(AuthenticationApiTests)


if __name__ == "__main__":
    unittest.main()
