import json, os, time
from datetime import datetime, timedelta, timezone
import psycopg, requests
from dotenv import load_dotenv
from pymongo import MongoClient, ReplaceOne

load_dotenv()
URL = "https://stream.wikimedia.org/v2/stream/recentchange"
WIKIS = {"idwiki", "enwiki"}
UA = f"RadarVandalisme/1.0 (tugas kuliah; {os.getenv('CONTACT_EMAIL', '')})"

db = MongoClient(os.environ["MONGO_URL"])["radar"]
db.raw_events.create_index("ingested_at", expireAfterSeconds=6 * 3600)


def clean_keys(ev):
    """MongoDB menolak nama field berawalan $ (contoh: $schema)."""
    return {k.lstrip("$"): v for k, v in ev.items()}


def transform(ev):
    """Event mentah -> baris bersih. Melempar error jika data tidak lengkap."""
    old = ev.get("length", {}).get("old") or 0  # halaman baru tidak punya 'old'
    new = ev["length"]["new"]
    user = ev["user"].strip()
    anon = user.startswith("~") or user.replace(".", "").isdigit() or user.count(":") > 2
    bot = bool(ev.get("bot"))
    # aturan curiga: bukan bot, dan menghapus >= 1000 byte atau > separuh isi
    lost = old - new
    suspicious = not bot and (lost >= 1000 or (old >= 200 and lost > old / 2))
    return {
        "event_id": ev["meta"]["id"], "wiki": ev["wiki"], "title": ev["title"].strip(),
        "username": user, "is_bot": bot, "is_anon": anon,
        "edited_at": datetime.fromtimestamp(ev["timestamp"], timezone.utc),
        "change_type": ev["type"], "old_len": old, "new_len": new,
        "is_minor": bool(ev.get("minor")), "is_suspicious": suspicious,
        "rev_id": ev["revision"]["new"],
    }


def load(conn, events):
    start = datetime.now(timezone.utc)
    rows, raw = [], []
    for ev in events:
        try:
            rows.append(transform(ev))
            raw.append(ReplaceOne({"_id": ev["meta"]["id"]},
                                  {**clean_keys(ev), "ingested_at": start}, upsert=True))
        except (KeyError, TypeError, ValueError) as e:
            db.rejected_events.insert_one(
                {"reason": repr(e), "event": clean_keys(ev), "at": start})
    if not rows:
        return
    db.raw_events.bulk_write(raw, ordered=False)  # 1. simpan mentah (staging)
    with conn.transaction(), conn.cursor() as cur:  # 2. urutan mengikuti FK
        cur.executemany("""insert into editors (wiki,username,is_bot,is_anon)
            values (%(wiki)s,%(username)s,%(is_bot)s,%(is_anon)s) on conflict do nothing""", rows)
        cur.executemany("""insert into pages (wiki,title)
            values (%(wiki)s,%(title)s) on conflict do nothing""", rows)
        cur.executemany("""insert into edits (event_id,page_id,editor_id,edited_at,change_type,
              old_len,new_len,is_minor,is_suspicious,rev_id)
            values (%(event_id)s,
              (select page_id from pages where wiki=%(wiki)s and title=%(title)s),
              (select editor_id from editors where wiki=%(wiki)s and username=%(username)s),
              %(edited_at)s,%(change_type)s,%(old_len)s,%(new_len)s,%(is_minor)s,
              %(is_suspicious)s,%(rev_id)s)
            on conflict (event_id) do nothing""", rows)
        loaded = cur.rowcount
    db.etl_logs.insert_one({"started_at": start, "finished_at": datetime.now(timezone.utc),
                            "rows_read": len(events), "rows_loaded": loaded, "status": "success"})
    print(f"dibaca={len(events)} dimuat={loaded}")


def cleanup(conn):
    limit = datetime.now(timezone.utc) - timedelta(days=2)
    with conn.transaction():
        conn.execute("delete from edits where edited_at < %s", (limit,))
    db.etl_logs.delete_many({"started_at": {"$lt": limit}})


def stream(last_id):
    headers = {"User-Agent": UA, "Accept": "text/event-stream"}
    if last_id:
        headers["Last-Event-ID"] = last_id  # lanjut dari posisi terakhir
    with requests.get(URL, headers=headers, stream=True, timeout=60) as r:
        r.raise_for_status()
        print("tersambung ke Wikimedia, menunggu data...")
        r.encoding = "utf-8"
        sid = None
        for line in r.iter_lines(chunk_size=1024, decode_unicode=True):
            if line.startswith("id:"):
                sid = line[3:].strip()
            elif line.startswith("data:"):
                try:
                    yield sid, json.loads(line[5:])
                except json.JSONDecodeError:
                    continue


def main():
    last_id, last_clean = None, 0
    while True:
        try:
            with psycopg.connect(os.environ["PG_ETL_URL"], autocommit=True) as conn:
                print("tersambung ke Supabase")
                batch, t = [], time.time()
                for sid, ev in stream(last_id):
                    if (ev.get("wiki") in WIKIS and ev.get("type") in ("edit", "new")
                            and ev.get("namespace") == 0):
                        batch.append(ev)
                    if len(batch) >= 100 or time.time() - t >= 5:
                        load(conn, batch)
                        batch, t, last_id = [], time.time(), sid
                        if time.time() - last_clean > 3600:
                            cleanup(conn)
                            last_clean = time.time()
        except KeyboardInterrupt:
            break
        except Exception as e:
            print("error, coba lagi 5 detik:", e)
            try:
                db.etl_logs.insert_one({"started_at": datetime.now(timezone.utc),
                                        "status": "error", "notes": repr(e)})
            except Exception:
                pass
            time.sleep(5)


if __name__ == "__main__":
    main()