-- PIOH-HRG · 005 · Bucket privado no Supabase Storage (ignorado fora do Supabase)
do $$ begin
  if exists(select 1 from information_schema.tables where table_schema = 'storage' and table_name = 'buckets') then
    insert into storage.buckets(id, name, public, file_size_limit, allowed_mime_types)
    values ('pioh', 'pioh', false, 2097152, array['image/jpeg']) on conflict (id) do nothing;
  end if;
end $$;
