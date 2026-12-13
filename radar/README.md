# Radar Vandalisme Wikipedia

Pipeline: Wikimedia EventStreams (SSE) -> etl.py -> MongoDB Atlas (mentah, log) + Supabase PostgreSQL (bersih) -> Streamlit

## Kenapa dua database
- MongoDB: event JSON, strukturnya beda-beda antar jenis event. Disimpan mentah 6 jam (TTL).
- PostgreSQL: data relasional (wiki, editor, halaman, edit), butuh constraint dan agregasi.
- Penghubung: edits.event_id = raw_events._id

## ERD
wikis 1--N pages 1--N edits N--1 editors N--1 wikis

## Mapping source ke target
| Event | Kolom |
|---|---|
| meta.id | edits.event_id |
| wiki | pages.wiki, editors.wiki |
| title | pages.title |
| user | editors.username (is_anon diturunkan) |
| bot | editors.is_bot |
| timestamp | edits.edited_at |
| type | edits.change_type |
| length.old, length.new | edits.old_len, new_len (delta dihitung) |
| minor | edits.is_minor |
| revision.new | edits.rev_id |

## Menjalankan
1. Install Python 3.11 atau 3.12.
2. Supabase: buat project. Buka schema.sql, ganti GANTI_PASSWORD_INI, jalankan di SQL Editor.
3. Atlas: buat cluster gratis, buat database user, tambahkan IP kamu di Network Access.
4. Salin .env.example menjadi .env, isi URL-nya. Karakter seperti @ atau # di password harus di-encode, jadi pakai huruf dan angka saja.
5. Di folder project:
       python -m venv .venv
       .venv\Scripts\activate
       pip install -r requirements.txt
       python etl.py
6. Terminal kedua:
       .venv\Scripts\activate
       streamlit run dashboard.py

## Pengujian
Jalankan tests.sql blok per blok, screenshot hasilnya untuk laporan.
Pada data yang masih sedikit, PostgreSQL bisa tetap memilih sequential scan. Biarkan ETL berjalan dulu.

## Backup
Matikan etl.py, lalu jalankan:

    python backup.py

Hasil: backup/backup_database.zip (SQL untuk PostgreSQL, JSON untuk MongoDB).

## Keterbatasan
- "Mencurigakan" hanya aturan ukuran teks, bukan vonis vandalisme.
- Postgres menyimpan 2 hari terakhir.
- Jika ETL dimatikan lalu dijalankan lagi, data selama mati tidak diambil.
