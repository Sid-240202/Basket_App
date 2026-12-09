from getpass import getpass
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy.engine import make_url


PROJECT_ROOT = Path(__file__).resolve().parents[1]
ENV_PATH = PROJECT_ROOT / ".env"


def build_database_url(connection_uri: str, password: str) -> str:
    if not password:
        raise ValueError("The database password cannot be empty.")

    url = make_url(connection_uri)
    if url.drivername not in {"postgresql", "postgresql+psycopg"}:
        raise ValueError("SUPABASE_DB_URL must use PostgreSQL.")

    return url.set(password=password).render_as_string(hide_password=False)


def main() -> None:
    values = dotenv_values(ENV_PATH)
    connection_uri = values.get("SUPABASE_DB_URL")
    if not connection_uri:
        raise SystemExit(
            "Set SUPABASE_DB_URL in .env to the URI shown under Supabase "
            "Connect > Direct > Connection string, then run this setup again."
        )

    password = getpass("Supabase database password (input hidden): ")
    confirmation = getpass("Confirm database password: ")
    if password != confirmation:
        raise SystemExit("Passwords did not match; .env was not changed.")

    try:
        configured_url = build_database_url(connection_uri, password)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc

    lines = ENV_PATH.read_text(encoding="utf-8").splitlines()
    for index, line in enumerate(lines):
        if line.partition("=")[0].strip() == "SUPABASE_DB_URL":
            lines[index] = f"SUPABASE_DB_URL={configured_url}"
            break
    else:
        lines.append(f"SUPABASE_DB_URL={configured_url}")

    ENV_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    ENV_PATH.chmod(0o600)
    print("Saved the database connection to .env without displaying the password.")


if __name__ == "__main__":
    main()
