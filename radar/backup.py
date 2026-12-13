import os, re, zipfile
from pathlib import Path
import psycopg
from psycopg import sql
from bson import json_util
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv()
HERE = Path(__file__).parent
OUT = HERE / "backup"
OUT.mkdir(exist_ok=True)
files = []

# PostgreSQL: skema + data dalam satu file SQL
TABLES = {
    "wikis": ["wiki", "language"],
    "editors": ["editor_id", "wiki", "username", "is_bot", "is_anon"],
    "pages": ["page_id", "wiki", "title"],
    "edits": ["event_id", "page_id", "editor_id", "edited_at", "change_type",
              "old_len", "new_len", "is_minor", "is_suspicious", "rev_id"],
}
schema = (HERE / "schema.sql").read_text(encoding="utf-8")
schema = re.sub(r"password '[^']*'", "password 'GANTI_PASSWORD_INI'", schema)

path = OUT / "postgres.sql"
with psycopg.connect(os.environ["PG_ETL_URL"]) as conn, open(path, "w", encoding="utf-8") as f:
    conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
    f.write(schema + "\n")
    for table, cols in TABLES.items():
        rows = conn.execute(sql.SQL("select {} from {}").format(
            sql.SQL(",").join(map(sql.Identifier, cols)), sql.Identifier(table))).fetchall()
        head = f"insert into {table} ({','.join(cols)}) overriding system value values "
        for row in rows:
            values = ",".join(sql.Literal(v).as_string(conn) for v in row)
            f.write(f"{head}({values}) on conflict do nothing;\n")
        print(f"postgres.{table}: {len(rows)} baris")
    for table, key in (("editors", "editor_id"), ("pages", "page_id")):
        f.write(f"select setval(pg_get_serial_sequence('{table}','{key}'), "
                f"coalesce(max({key}),1)) from {table};\n")
files.append(path)

# MongoDB: satu file JSON per collection
db = MongoClient(os.environ["MONGO_URL"])["radar"]
for name in db.list_collection_names():
    path = OUT / f"mongo_{name}.json"
    count = 0
    with open(path, "w", encoding="utf-8") as f:
        f.write("[")
        for doc in db[name].find():
            f.write(("," if count else "") + "\n" + json_util.dumps(doc, ensure_ascii=False))
            count += 1
        f.write("\n]\n")
    print(f"mongo.{name}: {count} dokumen")
    files.append(path)

target = OUT / "backup_database.zip"
with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
    for file in files:
        z.write(file, file.name)
print("selesai:", target)