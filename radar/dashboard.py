import os
from urllib.parse import quote
import pandas as pd
import psycopg
import streamlit as st
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv()
st.set_page_config(page_title="Radar Vandalisme Wikipedia", layout="wide")
st.title("Radar Vandalisme Wikipedia")


@st.cache_resource
def mongo():
    return MongoClient(os.environ["MONGO_URL"])["radar"]


def query(conn, sql, args):
    cur = conn.execute(sql, args)
    return pd.DataFrame(cur.fetchall(), columns=[c.name for c in cur.description])


def wib(column):
    """Waktu UTC dari database -> teks WIB."""
    return (pd.to_datetime(column, utc=True).dt.tz_convert("Asia/Jakarta")
            .dt.strftime("%d-%m-%Y %H:%M:%S"))


choice = st.sidebar.selectbox("Wikipedia", ["Semua", "idwiki", "enwiki"])
minutes = st.sidebar.slider("Rentang waktu (menit)", 5, 120, 15)
wikis = ["idwiki", "enwiki"] if choice == "Semua" else [choice]

BASE = """from edits e join pages p using (page_id) join editors d using (editor_id)
where p.wiki = any(%(w)s) and e.edited_at > now() - make_interval(mins => %(m)s)"""


@st.fragment(run_every=5)
def live():
    args = {"w": wikis, "m": minutes}
    with psycopg.connect(os.environ["PG_DASH_URL"]) as conn:
        k = query(conn, f"""select count(*) total,
            count(*) filter (where d.is_bot) bot,
            count(*) filter (where d.is_anon) anon,
            count(*) filter (where e.is_suspicious) sus {BASE}""", args).iloc[0]
        series = query(conn, """select minute, sum(total)::int as semua,
            sum(suspicious)::int as mencurigakan from edits_per_minute
            where wiki = any(%(w)s) and minute > now() - make_interval(mins => %(m)s)
            group by minute order by minute""", args)
        top = query(conn, f"""select p.wiki, p.title as artikel, count(*) as edit,
            count(distinct e.editor_id) as editor {BASE}
            group by p.wiki, p.title order by 3 desc limit 10""", args)
        sus = query(conn, f"""select e.event_id, e.edited_at, p.wiki, p.title, d.username,
            e.delta, e.rev_id {BASE} and e.is_suspicious
            order by e.edited_at desc limit 20""", args)

    total = int(k.total)
    pct = lambda n: f"{n / total:.0%}" if total else "0%"
    for col, label, value in zip(st.columns(4),
                                 ["Total edit", "Oleh bot", "Oleh anonim", "Mencurigakan"],
                                 [total, pct(k.bot), pct(k.anon), int(k.sus)]):
        col.metric(label, value)

    if total == 0:
        st.info("Belum ada data. Pastikan etl.py sedang berjalan.")
        return
    st.subheader("Edit per menit")
    st.line_chart(series.set_index("minute"))
    st.subheader("Artikel paling ramai diubah")
    st.dataframe(top, hide_index=True, use_container_width=True)
    st.subheader("Edit mencurigakan terbaru")
    if sus.empty:
        st.write("Tidak ada dalam rentang ini.")
    else:
        sus["edited_at"] = wib(sus["edited_at"])
        sus["diff"] = [f"https://{w[:2]}.wikipedia.org/w/index.php?diff={r}&title={quote(t)}"
                       for w, t, r in zip(sus.wiki, sus.title, sus.rev_id)]
        st.dataframe(sus.drop(columns=["event_id", "rev_id"]), hide_index=True,
                     use_container_width=True,
                     column_config={"edited_at": "waktu (WIB)",
                                    "diff": st.column_config.LinkColumn(display_text="Lihat")})
        raw = mongo().raw_events.find_one({"_id": sus.event_id.iloc[0]}, {"comment": 1})
        st.caption(f"Ringkasan edit teratas (MongoDB): {(raw or {}).get('comment') or '(kosong)'}")

    logs = pd.DataFrame(list(mongo().etl_logs.find({}, {"_id": 0}).sort("started_at", -1).limit(5)))
    for name in ("started_at", "finished_at"):
        if name in logs:
            logs[name] = wib(logs[name])
    st.subheader("Status pipeline")
    st.dataframe(logs, hide_index=True, use_container_width=True)


live()