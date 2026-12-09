import os
import subprocess
import sys
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class SupabaseConfigTests(unittest.TestCase):
    def test_database_url_is_required(self) -> None:
        environment = os.environ.copy()
        environment["SUPABASE_DB_URL"] = ""
        result = subprocess.run(
            [sys.executable, "-c", "import basket_app.config"],
            cwd=PROJECT_ROOT,
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("SUPABASE_DB_URL must be set", result.stderr)

    def test_postgresql_url_uses_psycopg(self) -> None:
        environment = os.environ.copy()
        environment["SUPABASE_DB_URL"] = (
            "postgresql://postgres:example-password@db.example.supabase.co:5432/postgres"
        )
        environment["PAI_SECRET_KEY"] = "test-only-secret-key-at-least-32-characters"
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "from basket_app.config import DATABASE_URL; print(DATABASE_URL)",
            ],
            cwd=PROJECT_ROOT,
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.stdout.startswith("postgresql+psycopg://"))

    def test_non_postgresql_url_is_rejected(self) -> None:
        environment = os.environ.copy()
        environment["SUPABASE_DB_URL"] = "mysql://db.example.invalid/app"
        environment["PAI_SECRET_KEY"] = "test-only-secret-key-at-least-32-characters"
        result = subprocess.run(
            [sys.executable, "-c", "import basket_app.config"],
            cwd=PROJECT_ROOT,
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("must use PostgreSQL", result.stderr)

    def test_database_password_placeholder_is_rejected(self) -> None:
        environment = os.environ.copy()
        environment["SUPABASE_DB_URL"] = (
            "postgresql://postgres:[YOUR-DATABASE-PASSWORD]"
            "@db.example.supabase.co:5432/postgres"
        )
        environment["PAI_SECRET_KEY"] = "test-only-secret-key-at-least-32-characters"
        result = subprocess.run(
            [sys.executable, "-c", "import basket_app.config"],
            cwd=PROJECT_ROOT,
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("still contains the password placeholder", result.stderr)

    def test_application_secret_is_required(self) -> None:
        environment = os.environ.copy()
        environment["SUPABASE_DB_URL"] = (
            "postgresql://postgres:example-password@db.example.supabase.co:5432/postgres"
        )
        environment["PAI_SECRET_KEY"] = ""
        result = subprocess.run(
            [sys.executable, "-c", "import basket_app.config"],
            cwd=PROJECT_ROOT,
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("PAI_SECRET_KEY must be at least 32 characters", result.stderr)


if __name__ == "__main__":
    unittest.main()
