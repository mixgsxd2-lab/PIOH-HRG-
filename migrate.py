"""Aplica migrations/*.sql em ordem, uma única vez cada (tabela schema_migrations)."""
import os, pathlib, sys
import psycopg2
from dotenv import load_dotenv

load_dotenv()


def main():
    conn = psycopg2.connect(os.environ["DATABASE_URL"], connect_timeout=15)
    conn.autocommit = False
    with conn, conn.cursor() as cur:
        cur.execute("create table if not exists schema_migrations (name text primary key, at timestamptz default now())")
        cur.execute("alter table schema_migrations enable row level security")
        cur.execute("select name from schema_migrations")
        done = {r[0] for r in cur.fetchall()}
    for f in sorted(pathlib.Path(__file__).with_name("migrations").glob("*.sql")):
        if f.name in done:
            continue
        with conn, conn.cursor() as cur:
            cur.execute(f.read_text(encoding="utf-8"))
            cur.execute("insert into schema_migrations(name) values (%s)", (f.name,))
        print("aplicada:", f.name)
    conn.close()


if __name__ == "__main__":
    sys.exit(main())
