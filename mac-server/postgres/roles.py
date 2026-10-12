"""Create or repair one Argos database login.

Each login is defined once, in sql/roles/<role>.sql: its attributes, settings
and grants, without a password. ensure() applies that file and sets the
password in one transaction, as the database owner inside the PostgreSQL
container. The statements are safe to repeat.
"""
from pathlib import Path
import subprocess

SQL = Path(__file__).resolve().parent / "sql/roles"
LIVE = "argos-postgres-postgres-1"
PSQL = 'exec psql -X -q -t -A -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d argos'


def run(sql, container=LIVE):
    """Run SQL as the database owner. Returns its output, or None when it failed."""
    # The SQL travels over stdin, never as a process argument. psql can echo a
    # failing statement, which may hold a password, so its errors are not shown.
    result = subprocess.run(["docker", "exec", "-i", container, "sh", "-c", PSQL],
                            input=sql, text=True, capture_output=True)
    return None if result.returncode else result.stdout.strip()


def exists(role, container=LIVE):
    return run(f"SELECT 1 FROM pg_roles WHERE rolname='{role}';", container) == "1"


def ensure(role, password, container=LIVE):
    """Apply sql/roles/<role>.sql and set the password. Returns False when it failed."""
    literal = "'" + password.replace("'", "''") + "'"
    sql = ("BEGIN;\n" + (SQL / f"{role}.sql").read_text()
           + f"\nALTER ROLE {role} PASSWORD {literal};\nCOMMIT;\n")
    return run(sql, container) is not None
