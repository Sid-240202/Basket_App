import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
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

    def _team_list(self, headers, name="Basket review"):
        response = self.client.post("/api/task-lists", json={"name": name}, headers=headers)
        self.assertEqual(response.status_code, 201)
        return f"/api/task-lists/{response.json()['id']}"

    def test_list_visibility_and_membership_roles(self):
        _, owner = self._account("list_owner")
        editor_id, collaborator = self._account("collaborator")
        _, outsider = self._account("outsider")
        path = self._team_list(owner)
        self.assertEqual(self.client.get(path).status_code, 401)
        self.assertEqual(self.client.get("/api/task-lists", headers=outsider).json(), [])
        self.assertEqual(self.client.get(path, headers=outsider).status_code, 404)
        invite = {"username": "COLLABORATOR", "role": "viewer"}
        self.assertEqual(self.client.put(f"{path}/members", json=invite, headers=owner).status_code, 204)
        viewer_lists = self.client.get("/api/task-lists", headers=collaborator).json()
        self.assertEqual([item["role"] for item in viewer_lists], ["viewer"])
        self.assertEqual(self.client.post(f"{path}/tasks", json={"title": "Check dates"}, headers=collaborator).status_code, 403)
        self.assertEqual(self.client.put(f"{path}/members", json=invite, headers=collaborator).status_code, 403)
        invite["role"] = "editor"
        self.assertEqual(self.client.put(f"{path}/members", json=invite, headers=owner).status_code, 204)
        result = self.client.post(f"{path}/tasks", json={
            "title": "Check dates", "assignee_id": editor_id,
        }, headers=collaborator)
        self.assertEqual(result.status_code, 201)
        self.assertEqual(self.client.delete(f"{path}/members/{editor_id}", headers=owner).status_code, 204)
        self.assertEqual(self.client.get(path, headers=collaborator).status_code, 404)
        remaining = self.client.get(path, headers=owner).json()["tasks"][0]
        self.assertIsNone(remaining["assignee_id"])
        self.assertEqual(remaining["creator"], "collaborator")

    def test_assignment_filters_and_task_isolation(self):
        owner_id, owner = self._account("team_owner")
        editor_id, editor = self._account("team_editor")
        outsider_id, _ = self._account("outside_team")
        path = self._team_list(owner)
        another = self._team_list(owner, "Separate list")
        self.assertEqual(self.client.put(f"{path}/members", headers=owner, json={
            "username": "team_editor", "role": "editor",
        }).status_code, 204)
        self.assertEqual(self.client.post(f"{path}/tasks", headers=owner, json={
            "title": "Invalid", "assignee_id": outsider_id,
        }).status_code, 422)
        first = self.client.post(f"{path}/tasks", headers=owner, json={
            "title": "Clean", "assignee_id": editor_id,
        }).json()["id"]
        second = self.client.post(f"{path}/tasks", headers=editor, json={
            "title": "Review", "assignee_id": owner_id,
        }).json()["id"]
        def task_ids(scope):
            response = self.client.get(f"{path}?scope={scope}", headers=editor)
            return [task["id"] for task in response.json()["tasks"]]
        self.assertEqual(task_ids("assigned"), [first])
        self.assertEqual(task_ids("created"), [second])
        self.assertEqual(task_ids("all"), [second, first])
        self.assertTrue(self.client.get(f"{path}?limit=1", headers=editor).json()["has_more"])
        self.assertEqual(self.client.put(f"{another}/tasks/{first}", headers=owner, json={"title": "Wrong list"}).status_code, 404)
        self.assertEqual(self.client.get(f"{another}/tasks/{first}/comments", headers=owner).status_code, 404)
        self.assertEqual(self.client.put(f"{path}/tasks/{first}", headers=editor, json={
            "title": "Clean done", "assignee_id": editor_id, "completed": True,
        }).status_code, 200)
        self.assertTrue(self.client.get(path, headers=owner).json()["tasks"][1]["completed"])

    def test_comment_thread_mentions_and_admin_review_permissions(self):
        _, owner = self._account("comment_owner")
        _, editor = self._account("comment_editor")
        _, viewer = self._account("comment_viewer")
        _, admin = self._account("task_reviewer", admin=True)
        path = self._team_list(owner)
        for username, role in (("comment_editor", "editor"), ("comment_viewer", "viewer")):
            self.assertEqual(self.client.put(f"{path}/members", headers=owner, json={
                "username": username, "role": role,
            }).status_code, 204)
        task_id = self.client.post(f"{path}/tasks", headers=owner, json={"title": "Review cleaning"}).json()["id"]
        task = f"{path}/tasks/{task_id}"
        thread = f"{task}/comments"
        self.assertEqual(self.client.get(path, headers=admin).json()["role"], "reviewer")
        self.assertEqual(self.client.put(task, headers=admin, json={"title": "Read only"}).status_code, 403)
        self.assertEqual(self.client.delete(task, headers=admin).status_code, 403)
        self.assertEqual(self.client.put(f"{path}/members", headers=admin, json={
            "username": "task_reviewer", "role": "editor",
        }).status_code, 403)
        self.assertEqual(self.client.post(thread, headers=viewer, json={"body": "No write access"}).status_code, 403)
        for invalid in ("@unknown check this", " ", "broken\x00text"):
            self.assertEqual(self.client.post(thread, headers=editor, json={"body": invalid}).status_code, 422)
        self.assertEqual(self.client.post(thread, headers=editor, json={
            "body": "@comment_owner Source checked. Contact notes@example.com.",
        }).status_code, 201)
        self.assertEqual(self.client.post(thread, headers=admin, json={
            "body": "@comment_editor Review complete.",
        }).status_code, 201)
        page = self.client.get(f"{thread}?limit=1", headers=viewer).json()
        self.assertTrue(page["has_more"])
        self.assertEqual(page["comments"][0]["author"], "task_reviewer")
        self.assertEqual(self.client.delete(task, headers=editor).status_code, 204)
        self.assertEqual(self.client.get(thread, headers=owner).status_code, 404)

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
        audit = self.client.get("/auth/admin/audit?action=basket_item_deleted", headers=headers).json()
        self.assertEqual(len(audit), 1)
        self.assertIsNone(audit[0]["target_id"])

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

    def test_admin_import_supports_all_analyst_analytics_and_filters(self) -> None:
        _, admin = self._account("import_admin", admin=True)
        _, analyst = self._account("read_only_analyst")
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "baskets.csv"
            source.write_text(
                "Member_number,Date,itemDescription\n"
                "11,01-01-2015,whole milk\n11,01-01-2015,whole milk\n11,01-01-2015,bread\n"
                "12,02-02-2015,whole milk\n12,02-02-2015,apple\ninvalid,01-01-2015,pear\n",
                encoding="utf-8",
            )
            with patch("basket_app.api.DEFAULT_CSV", source):
                imported = self.client.post("/api/import", headers=admin)
                refreshed = self.client.post("/api/import", headers=admin)
        self.assertEqual(imported.status_code, 200, imported.text)
        self.assertEqual(refreshed.status_code, 200, refreshed.text)
        self.assertEqual(refreshed.json()["summary"], imported.json()["summary"])
        self.assertEqual(imported.json()["repeated_rows"], 1)
        self.assertEqual(imported.json()["rejected_rows"], 1)
        expected = {
            "/api/summary": {"records": 5, "baskets": 2, "items": 3, "members": 2},
            "/api/items": ["apple", "bread", "whole milk"],
            "/api/members": [11, 12],
            "/api/analytics/top-items?limit=1": [{"item_name": "whole milk", "purchases": 3}],
            "/api/analytics/top-items?limit=1&descending=false": [{"item_name": "apple", "purchases": 1}],
            "/api/analytics/active-members?limit=1": [{"member_number": 11, "baskets": 1, "purchases": 3}],
            "/api/analytics/monthly-activity": [{"month": "2015-01", "baskets": 1}, {"month": "2015-02", "baskets": 1}],
            "/api/analytics/daily-activity": [{"date": "2015-01-01", "baskets": 1}, {"date": "2015-02-02", "baskets": 1}],
            "/api/analytics/basket-sizes": [{"basket_size": 2, "basket_count": 1}, {"basket_size": 3, "basket_count": 1}],
            "/api/analytics/common-pairs?limit=1": [{"item_a": "apple", "item_b": "whole milk", "baskets_together": 1}],
            "/api/analytics/recommendations?item_name=whole%20milk": [
                {"item_name": "apple", "baskets_together": 1}, {"item_name": "bread", "baskets_together": 1},
            ],
        }
        for route, value in expected.items():
            with self.subTest(route=route):
                result = self.client.get(route, headers=analyst)
                self.assertEqual(result.status_code, 200, result.text)
                self.assertEqual(result.json(), value)
        records = self.client.get("/api/records", headers=analyst, params={
            "member_number": 11, "item_name": "milk", "start_date": "2015-01-01",
            "end_date": "2015-01-01", "min_basket_size": 3,
        }).json()
        self.assertEqual([(row["item_name"], row["quantity"]) for row in records], [("whole milk", 2)])
        first = self.client.get("/api/records?limit=1", headers=analyst).json()
        second = self.client.get("/api/records?limit=1&offset=1", headers=analyst).json()
        self.assertEqual(len(first), 1)
        self.assertEqual(len(second), 1)
        self.assertNotEqual(first, second)
        for name in ("popular-items", "monthly-baskets", "active-members"):
            with self.subTest(query=name):
                result = self.client.get(f"/api/queries/{name}", headers=analyst)
                self.assertEqual(result.status_code, 200, result.text)
                self.assertTrue(result.json()["rows"])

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
            ("GET", "/auth/admin/overview", None),
            ("GET", "/auth/admin/audit", None),
            ("POST", f"/auth/admin/users/{account_id}/actions", {"action": "unblock", "reason": "test reason"}),
            ("POST", f"/auth/admin/users/{account_id}/actions", {"action": "grant_admin", "reason": "test reason"}),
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
        self.assertEqual(self.client.get("/auth/admin/overview", headers=admin).json(), {
            "active_analysts": 1, "blocked_analysts": 0, "moderation_actions_last_7_days": 0,
        })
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
                self.assertEqual(self.client.get("/auth/admin/overview", headers=admin).json()["blocked_analysts"], 1)
        self.assertEqual(self.client.get("/auth/me", headers=restored).status_code, 401)
        events = self.client.get("/auth/admin/audit", headers=admin).json()
        self.assertEqual([event["action"] for event in events], ["revoke_sessions", "unblock", "login_failed", "block"])
        self.assertTrue(all(event["target_id"] == analyst_id for event in events))
        self.assertIsNone(events[2]["actor_id"])
        self.assertTrue(all(event["actor_id"] == admin_id for event in events if event["action"] != "login_failed"))
        filtered = self.client.get("/auth/admin/audit", headers=admin, params={
            "target_id": analyst_id, "action": "block",
        })
        self.assertEqual(filtered.json(), [events[-1]])
        self.assertEqual(self.client.get(f"/auth/admin/audit?target_id={admin_id}", headers=admin).json(), [])
        self.assertEqual(self.client.get("/auth/admin/audit?action=invalid", headers=admin).status_code, 422)
        self.assertEqual(self.client.get("/auth/admin/overview", headers=admin).json(), {
            "active_analysts": 1, "blocked_analysts": 0, "moderation_actions_last_7_days": 3,
        })

    def test_admin_can_grant_admin_to_active_analyst_and_audit(self) -> None:
        admin_id, admin = self._account("promoting_admin", admin=True)
        target_id, target_token = self._account("promoted_user")
        path = f"/auth/admin/users/{target_id}/actions"

        blocked_id, _ = self._account("blocked_user")
        with self.engine.begin() as conn:
            conn.execute(text("UPDATE users SET is_active = false WHERE id = :id"), {"id": blocked_id})
        blocked_path = f"/auth/admin/users/{blocked_id}/actions"
        blocked = self.client.post(blocked_path, headers=admin, json={
            "action": "grant_admin", "reason": "role change approved",
        })
        self.assertEqual(blocked.status_code, 409)

        promoted = self.client.post(path, headers=admin, json={
            "action": "grant_admin", "reason": "role change approved",
        })
        self.assertEqual(promoted.status_code, 200, promoted.text)
        self.assertEqual(promoted.json()["role"], "admin")
        self.assertEqual(self.client.get("/auth/me", headers=target_token).status_code, 401)

        events = self.client.get("/auth/admin/audit", headers=admin, params={
            "target_id": target_id, "action": "admin_granted",
        }).json()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["actor_id"], admin_id)
        self.assertEqual(events[0]["reason"], "role change approved")
        promoted_token = self._login("promoted_user")
        self.assertEqual(self.client.get("/auth/admin/users", headers=promoted_token).status_code, 200)
        self.assertEqual(self.client.post(f"/auth/admin/users/{admin_id}/actions", headers=admin, json={
            "action": "revoke_admin", "reason": "self-demotion forbidden",
        }).status_code, 403)
        demoted = self.client.post(path, headers=admin, json={
            "action": "revoke_admin", "reason": "return to analyst access",
        })
        self.assertEqual(demoted.status_code, 200, demoted.text)
        self.assertEqual(demoted.json()["role"], "user")
        self.assertEqual(self.client.get("/auth/me", headers=promoted_token).status_code, 401)
        self.assertEqual(self.client.get("/auth/admin/users", headers=self._login("promoted_user")).status_code, 403)
        self.assertEqual(len(self.client.get("/auth/admin/audit?action=admin_revoked", headers=admin).json()), 1)

    def test_private_csv_crud_and_owner_isolation(self) -> None:
        _, analyst = self._account("upload_owner")
        _, admin = self._account("upload_admin", admin=True)
        endpoint = "/api/private-dataset"
        csv = "Member_number,Date,itemDescription\n1,01-01-2021,milk\n1,01-01-2021,milk\n1,01-01-2021,bread\ninvalid,01-01-2021,pear\n"
        headers = {**analyst, "Content-Type": "text/csv"}
        self.assertEqual(self.client.put(endpoint, content=csv).status_code, 401)
        self.assertEqual(self.client.put(endpoint, headers=analyst, content=csv).status_code, 415)
        uploaded = self.client.put(endpoint, headers=headers, content=csv)
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        self.assertEqual(uploaded.json()["item_occurrences"], 3)
        self.assertEqual(uploaded.json()["rejected_rows"], 1)
        self.assertEqual(uploaded.json()["repeated_rows"], 1)
        self.assertEqual(self.client.get(endpoint, headers=admin).json(), None)
        self.assertEqual(self.client.get(f"{endpoint}/export", headers=admin).status_code, 404)
        self.assertEqual(self.client.delete(endpoint, headers=admin).status_code, 204)
        self.assertEqual(self.client.get(endpoint, headers=analyst).json(), uploaded.json())
        self.assertIn("1,2021-01-01,milk,2", self.client.get(f"{endpoint}/export", headers=analyst).text)
        self.assertEqual(self.client.put(endpoint, headers=headers, content="bad header\n1").status_code, 400)
        with patch("basket_app.personal_data.MAX_CSV_BYTES", 10):
            self.assertEqual(self.client.put(endpoint, headers=headers, content=csv).status_code, 413)
        self.assertEqual(self.client.get(endpoint, headers=analyst).json(), uploaded.json())
        replacement = self.client.put(endpoint, headers=headers, content=csv.replace("milk", "apple"))
        self.assertEqual(replacement.json()["top_items"][0]["item_name"], "apple")
        self.assertEqual(self.client.get("/api/summary", headers=analyst).json()["records"], 0)
        self.assertEqual(self.client.delete(endpoint, headers=analyst).status_code, 204)
        self.assertIsNone(self.client.get(endpoint, headers=analyst).json())

    def test_registration_control_preserves_existing_login(self) -> None:
        self._account("existing_user")
        with patch("basket_app.auth.ALLOW_REGISTRATION", False):
            self.assertEqual(self.client.get("/auth/options").json(), {"allow_registration": False})
            response = self.client.post("/auth/register", json={
                "username": "pending_user", "email": "pending@example.com", "password": "test-only-password",
            })
            self.assertEqual(response.status_code, 403)
            self._login("existing_user")

    def test_database_errors_have_safe_reference(self) -> None:
        _, analyst = self._account("db_error_user")
        with patch("basket_app.repositories.BasketRepository.summary", side_effect=OperationalError(
            "test statement", {}, Exception("private database detail"),
        )):
            with self.assertLogs("uvicorn.error", level="ERROR") as log:
                response = self.client.get("/api/summary", headers=analyst)
        self.assertEqual(response.status_code, 503)
        self.assertIn("Reference", response.json()["detail"])
        self.assertNotIn("private database detail", response.text + "\n".join(log.output))


AuthenticationApiTests = unittest.skipUnless(
    os.getenv("SUPABASE_TEST_DB_URL"),
    "Set SUPABASE_TEST_DB_URL to a dedicated Supabase test project.",
)(AuthenticationApiTests)


if __name__ == "__main__":
    unittest.main()
