create table if not exists wikis (
  wiki text primary key,
  language text not null
);
insert into wikis values ('idwiki','Indonesia'), ('enwiki','Inggris') on conflict do nothing;

create table if not exists editors (
  editor_id bigint generated always as identity primary key,
  wiki text not null references wikis,
  username text not null,
  is_bot boolean not null,
  is_anon boolean not null,
  unique (wiki, username)
);

create table if not exists pages (
  page_id bigint generated always as identity primary key,
  wiki text not null references wikis,
  title text not null,
  unique (wiki, title)
);

create table if not exists edits (
  event_id text primary key,
  page_id bigint not null references pages,
  editor_id bigint not null references editors,
  edited_at timestamptz not null,
  change_type text not null check (change_type in ('edit','new')),
  old_len int not null check (old_len >= 0),
  new_len int not null check (new_len >= 0),
  delta int generated always as (new_len - old_len) stored,
  is_minor boolean not null,
  is_suspicious boolean not null,
  rev_id bigint not null
);
create index if not exists idx_edits_time on edits (edited_at desc);
create index if not exists idx_edits_suspicious on edits (edited_at desc) where is_suspicious;

create or replace view edits_per_minute with (security_invoker = true) as
select date_trunc('minute', e.edited_at) as minute, p.wiki,
       count(*) as total,
       count(*) filter (where e.is_suspicious) as suspicious
from edits e join pages p using (page_id)
group by 1, 2;

-- Hak akses: dashboard hanya boleh membaca. GANTI password-nya.
do $$ begin
  if not exists (select 1 from pg_roles where rolname = 'dashboard_reader') then
    create role dashboard_reader login password 'GANTI_PASSWORD_INI';
  end if;
end $$;
grant usage on schema public to dashboard_reader;
grant select on wikis, editors, pages, edits, edits_per_minute to dashboard_reader;

-- RLS menutup akses lewat API publik Supabase
do $$ declare t text; begin
  foreach t in array array['wikis','editors','pages','edits'] loop
    execute format('alter table %I enable row level security', t);
    execute format('drop policy if exists baca on %I', t);
    execute format('create policy baca on %I for select to dashboard_reader using (true)', t);
  end loop;
end $$;
