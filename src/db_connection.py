import os
from functools import lru_cache
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, Engine

ENV_PATH = Path(__file__).resolve().parent.parent / ".env"
REQUIRED_CREDENTIALS = ["DB_HOST", "DB_PORT", "DB_NAME", "DB_USER", "DB_PASSWORD"]

# daftar tabel pada skema public, dipakai saat uji koneksi
_TABLE_LIST_QUERY = """
SELECT table_name
FROM information_schema.tables
WHERE table_schema = 'public'
ORDER BY table_name
"""


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    """membuat engine sqlalchemy (driver psycopg2) satu kali, lalu dipakai ulang."""
    # kredensial dibaca dari file .env
    load_dotenv(ENV_PATH)
    missing_credentials = []
    for name in REQUIRED_CREDENTIALS:
        if not os.getenv(name):
            missing_credentials.append(name)

    if missing_credentials:
        missing_names = ", ".join(missing_credentials)
        message = f"Kredensial basis data belum lengkap di {ENV_PATH}: {missing_names}"
        raise RuntimeError(message)

    # url koneksi postgresql dengan driver psycopg2
    url = URL.create(
        "postgresql+psycopg2",
        host=os.getenv("DB_HOST"),
        port=int(os.getenv("DB_PORT")),
        database=os.getenv("DB_NAME"),
        username=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
    )
    engine = create_engine(url, pool_pre_ping=True)

    return engine


def query_dataframe(sql: str, **parameters) -> pd.DataFrame:
    """menjalankan kueri select ke data mart.

    hasil kueri dikembalikan sebagai dataframe.
    """
    with get_engine().connect() as connection:
        result = pd.read_sql(text(sql), connection, params=parameters)

    return result


if __name__ == "__main__":
    import sys

    project_root = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(project_root))

    with get_engine().connect() as connection:
        version = connection.execute(text("SELECT version()")).scalar()
        table_rows = connection.execute(text(_TABLE_LIST_QUERY))
        tables = table_rows.scalars().all()

    table_names = ", ".join(tables)
    if not table_names:
        table_names = "(belum ada, jalankan sql/schema.sql di pgAdmin 4)"

    print("Terhubung:", version)
    print("Tabel:", table_names)
