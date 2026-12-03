-- PIOH-HRG · 003 · RLS e privilégios. O backend conecta como dono das tabelas;
-- o frontend nunca escreve no banco. anon/authenticated só leem rt_events (sem dados pessoais).
do $$ declare t text; begin
  for t in select tablename from pg_tables where schemaname = 'public' loop
    execute format('alter table %I enable row level security', t);
    if exists(select 1 from pg_roles where rolname = 'anon') then
      execute format('revoke all on %I from anon, authenticated', t);
    end if;
  end loop;
  if exists(select 1 from pg_roles where rolname = 'anon') then
    execute 'revoke all on schema app from anon, authenticated';
    execute 'revoke all on all functions in schema app from public, anon, authenticated';
    execute 'grant select on rt_events to anon, authenticated';
  end if;
end $$;

drop policy if exists rt_read on rt_events;
create policy rt_read on rt_events for select using (true);

do $$ begin
  if exists(select 1 from pg_publication where pubname = 'supabase_realtime')
     and not exists(select 1 from pg_publication_tables where pubname = 'supabase_realtime' and tablename = 'rt_events') then
    execute 'alter publication supabase_realtime add table rt_events';
  end if;
end $$;
