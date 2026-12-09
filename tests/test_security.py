from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from pydantic import ValidationError
from sqlalchemy.engine import make_url

from basket_app.env_setup import build_database_url
from basket_app.schemas import UserCreate
from basket_app.security import hash_password, verify_password


class PasswordSecurityTests(unittest.TestCase):
    def test_registration_requires_at_least_twelve_characters(self) -> None:
        with self.assertRaises(ValidationError):
            UserCreate(
                username="basket_user",
                email="basket.user@example.com",
                password="elevenchars",
            )

        user = UserCreate(
            username="basket_user",
            email="basket.user@example.com",
            password="twelve-chars",
        )
        self.assertEqual(user.password, "twelve-chars")

    def test_passwords_are_stored_as_argon2id_hashes(self) -> None:
        password = "test-only-password-123"
        password_hash = hash_password(password)

        self.assertTrue(password_hash.startswith("$argon2id$"))
        self.assertNotIn(password, password_hash)
        self.assertTrue(verify_password(password, password_hash))
        self.assertFalse(verify_password("incorrect-password", password_hash))

    def test_env_setup_encodes_database_passwords_without_changing_host(self) -> None:
        connection_uri = (
            "postgresql://postgres:[YOUR-DATABASE-PASSWORD]"
            "@db.example.supabase.co:5432/postgres"
        )
        password = "contains@reserved:characters/and spaces"

        configured_url = build_database_url(connection_uri, password)
        parsed_url = make_url(configured_url)

        self.assertEqual(parsed_url.password, password)
        self.assertEqual(parsed_url.host, "db.example.supabase.co")
        self.assertEqual(parsed_url.database, "postgres")

    def test_env_setup_writes_private_file_without_printing_password(self) -> None:
        password = "test-only-database-password"
        with tempfile.TemporaryDirectory() as directory:
            env_path = Path(directory) / ".env"
            env_path.write_text(
                "SUPABASE_DB_URL=postgresql://postgres:[YOUR-DATABASE-PASSWORD]"
                "@db.example.supabase.co:5432/postgres\n",
                encoding="utf-8",
            )
            output = StringIO()
            with (
                patch("basket_app.env_setup.ENV_PATH", env_path),
                patch("basket_app.env_setup.getpass", side_effect=[password, password]),
                redirect_stdout(output),
            ):
                from basket_app.env_setup import main

                main()

            contents = env_path.read_text(encoding="utf-8")
            self.assertIn(password, contents)
            self.assertNotIn(password, output.getvalue())
            self.assertEqual(stat.S_IMODE(env_path.stat().st_mode), 0o600)


if __name__ == "__main__":
    unittest.main()
