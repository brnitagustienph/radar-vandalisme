-- Jalankan SATU blok per kali di Supabase SQL Editor. Matikan etl.py dulu.

-- 1. Harus DITOLAK: panjang negatif (CHECK)
insert into edits (event_id,page_id,editor_id,edited_at,change_type,old_len,new_len,is_minor,is_suspicious,rev_id)
select 'tes1', p.page_id, e.editor_id, now(), 'edit', 10, -5, false, false, 1
from pages p, editors e limit 1;

-- 2. Harus DITOLAK: halaman tidak ada (FOREIGN KEY)
insert into edits (event_id,page_id,editor_id,edited_at,change_type,old_len,new_len,is_minor,is_suspicious,rev_id)
select 'tes2', -1, editor_id, now(), 'edit', 1, 2, false, false, 1 from editors limit 1;

-- 3. Harus DITOLAK: wiki ganda (PRIMARY KEY)
insert into wikis values ('idwiki','Indonesia');

-- 4. Performa SEBELUM index (index dikembalikan oleh rollback)
begin;
drop index idx_edits_time;
explain analyze select * from edits order by edited_at desc limit 50;
rollback;

-- 5. Performa SESUDAH index
explain analyze select * from edits order by edited_at desc limit 50;

-- 6. Kualitas data: semua hasil harus 0
select
  (select count(*) from edits where new_len < 0 or old_len < 0) as panjang_invalid,
  (select count(*) from edits where edited_at > now() + interval '5 minutes') as waktu_masa_depan,
  (select count(*) from edits e join pages p using (page_id)
     join editors d using (editor_id) where p.wiki <> d.wiki) as wiki_tidak_cocok;
