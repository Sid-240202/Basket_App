import os
import unittest
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.exc import DataError, IntegrityError

from supabase_test_support import configure_test_database, reset_test_database


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class SupabaseMigrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.base, cls.engine = configure_test_database()

    @classmethod
    def tearDownClass(cls) -> None:
        reset_test_database(cls.engine, cls.base, create_schema=False)
        cls.engine.dispose()

    def _upgrade(self) -> None:
        command.upgrade(Config(str(PROJECT_ROOT / "alembic.ini")), "head")

    def test_upgrade_adopts_existing_basket_rows_and_adds_user_table(self) -> None:
        reset_test_database(self.engine, self.base, create_schema=False)
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE members (member_number INTEGER PRIMARY KEY CHECK (member_number > 0))"
            )
            connection.exec_driver_sql(
                "CREATE TABLE items (item_id INTEGER PRIMARY KEY, item_name VARCHAR NOT NULL UNIQUE)"
            )
            connection.exec_driver_sql(
                "CREATE TABLE transactions ("
                "transaction_id INTEGER PRIMARY KEY, "
                "member_number INTEGER NOT NULL REFERENCES members(member_number), "
                "purchase_date TEXT NOT NULL, "
                "UNIQUE (member_number, purchase_date))"
            )
            connection.exec_driver_sql(
                "CREATE TABLE basket_items ("
                "transaction_id INTEGER NOT NULL REFERENCES transactions(transaction_id) ON DELETE CASCADE, "
                "item_id INTEGER NOT NULL REFERENCES items(item_id), "
                "quantity INTEGER NOT NULL CHECK (quantity > 0), "
                "PRIMARY KEY (transaction_id, item_id))"
            )
            connection.exec_driver_sql(
                "CREATE INDEX ix_transactions_member ON transactions(member_number)"
            )
            connection.exec_driver_sql(
                "CREATE INDEX ix_transactions_date ON transactions(purchase_date)"
            )
            connection.exec_driver_sql(
                "CREATE INDEX ix_basket_items_item ON basket_items(item_id)"
            )
            connection.exec_driver_sql("INSERT INTO members VALUES (22)")
            connection.exec_driver_sql("INSERT INTO items VALUES (1, 'bread')")
            connection.exec_driver_sql(
                "INSERT INTO transactions VALUES (1, 22, '2015-01-01')"
            )
            connection.exec_driver_sql("INSERT INTO basket_items VALUES (1, 1, 3)")

        self._upgrade()

        table_names = set(inspect(self.engine).get_table_names())
        self.assertIn("users", table_names)
        self.assertIn("alembic_version", table_names)
        with self.engine.connect() as connection:
            quantity = connection.scalar(
                text("SELECT quantity FROM basket_items WHERE transaction_id = 1")
            )
        self.assertEqual(quantity, 3)

    def test_upgrade_creates_a_fresh_schema(self) -> None:
        reset_test_database(self.engine, self.base, create_schema=False)
        self._upgrade()

        table_names = set(inspect(self.engine).get_table_names())
        self.assertTrue(
            {"users", "members", "items", "transactions", "basket_items", "account_audit_events", "private_datasets"}.issubset(
                table_names
            )
        )

    def test_purchase_date_requires_a_valid_iso_day(self) -> None:
        reset_test_database(self.engine, self.base, create_schema=False)
        self._upgrade()
        insert = text("INSERT INTO transactions (member_number, purchase_date) VALUES (22, :day)")
        with self.engine.begin() as connection:
            connection.execute(text("INSERT INTO members VALUES (22)"))
            connection.execute(insert, {"day": "2016-02-29"})
        for day in ("29-02-2016", "2015-2-01", "2015-02-29", "2015-01-01 12:00"):
            with self.subTest(day=day), self.assertRaises((DataError, IntegrityError)):
                with self.engine.begin() as connection:
                    connection.execute(insert, {"day": day})

    def test_account_upgrade_preserves_legacy_users_and_enables_rls(self) -> None:
        reset_test_database(self.engine, self.base, create_schema=False)
        command.upgrade(Config(str(PROJECT_ROOT / "alembic.ini")), "0001_basket_users")
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO users(username, email, password_hash, is_active) "
                "VALUES ('legacy', 'legacy@example.com', 'fixture-hash', false)"
            )
        self._upgrade()
        with self.engine.connect() as connection:
            account = connection.execute(text(
                "SELECT role, session_version, is_active, password_hash FROM users WHERE username = 'legacy'"
            )).one()
            self.assertEqual(tuple(account), ("user", 0, False, "fixture-hash"))
            protected = set(connection.scalars(text(
                "SELECT relname FROM pg_class WHERE relnamespace = 'public'::regnamespace AND relrowsecurity"
            )))
            self.assertTrue({"users", "members", "items", "transactions", "basket_items", "account_audit_events", "private_datasets"} <= protected)

    def test_private_dataset_upgrade_preserves_existing_audit_events(self) -> None:
        reset_test_database(self.engine, self.base, create_schema=False)
        command.upgrade(Config(str(PROJECT_ROOT / "alembic.ini")), "0002_account_roles")
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO users (username,email,password_hash) VALUES ('legacy', 'legacy@example.com', 'fixture')"
            )
            connection.exec_driver_sql(
                "INSERT INTO account_audit_events (target_id,action,reason,created_at) "
                "SELECT id,'admin_granted','existing event',now() FROM users"
            )
        self._upgrade()
        with self.engine.connect() as connection:
            self.assertEqual(connection.scalar(text("SELECT reason FROM account_audit_events")), "existing event")
            self.assertEqual(connection.scalar(text("SELECT count(*) FROM private_datasets")), 0)

    def test_shared_tasks_upgrade_preserves_private_dataset_and_enables_rls(self) -> None:
        reset_test_database(self.engine, self.base, create_schema=False)
        command.upgrade(Config(str(PROJECT_ROOT / "alembic.ini")), "0003_private_datasets")
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO users (username,email,password_hash) VALUES ('legacy', 'legacy@example.com', 'fixture')"
            )
            connection.exec_driver_sql(
                "INSERT INTO private_datasets (user_id,rows,source_rows,rejected_rows,repeated_rows,updated_at) "
                "SELECT id,'[]',1,0,0,now() FROM users"
            )
        self._upgrade()
        with self.engine.connect() as connection:
            self.assertEqual(connection.scalar(text("SELECT source_rows FROM private_datasets")), 1)
            protected = set(connection.scalars(text(
                "SELECT relname FROM pg_class WHERE relnamespace = 'public'::regnamespace AND relrowsecurity"
            )))
            self.assertTrue({"task_lists", "task_list_members", "todos", "todo_comments"} <= protected)


SupabaseMigrationTests = unittest.skipUnless(
    os.getenv("SUPABASE_TEST_DB_URL"),
    "Set SUPABASE_TEST_DB_URL to a dedicated Supabase test project.",
)(SupabaseMigrationTests)


if __name__ == "__main__":
    unittest.main()
