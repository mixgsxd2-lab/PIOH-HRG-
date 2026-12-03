-- PIOH-HRG · 001 · Estrutura
create extension if not exists pgcrypto;

create table if not exists modules (
  id smallserial primary key,
  slug text unique not null,
  name text not null,
  icon text not null default 'bi-grid',
  color text not null default '#1565C0'
);

create table if not exists companies (
  id serial primary key,
  name text not null,
  kind text not null check (kind in ('empresa','cooperativa')),
  cnpj text unique,
  active boolean not null default true,
  created_at timestamptz not null default now()
);

create table if not exists users (
  id serial primary key,
  matricula text unique not null check (matricula ~ '^[0-9A-Za-z]{2,20}$'),
  full_name text not null check (length(trim(full_name)) >= 3),
  social_name text,
  cpf text unique check (cpf is null or cpf ~ '^[0-9]{11}$'),
  bond text not null default 'clt' check (bond in ('clt','cooperado','terceirizado','pj','estagiario')),
  company_id int references companies(id),
  sector text,
  job_title text,
  admission_date date,
  role text not null default 'operador' check (role in ('admin','central','gestor','operador')),
  password_hash text,
  active boolean not null default true,
  terminated_at date,
  termination_reason text,
  failed_logins smallint not null default 0,
  locked_until timestamptz,
  created_at timestamptz not null default now(),
  check (active or (terminated_at is not null and length(coalesce(termination_reason,'')) >= 10))
);

create table if not exists user_modules (
  user_id int references users(id) on delete cascade,
  module_id smallint references modules(id),
  primary key (user_id, module_id)
);

create table if not exists environments (
  id serial primary key,
  floor text not null,
  sector text not null,
  room text,
  bed text,
  description text,
  code text unique not null,
  qr_token text unique not null default encode(gen_random_bytes(9),'hex'),
  is_bed boolean generated always as (bed is not null and bed <> '') stored,
  bed_status text not null default 'liberado'
    check (bed_status in ('liberado','ocupado','higienizacao','bloqueado','aguardando_checagem')),
  status_changed_at timestamptz not null default now(),
  active boolean not null default true,
  created_at timestamptz not null default now()
);
create index if not exists ix_env_sector on environments(sector);

create table if not exists bed_status_log (
  id bigserial primary key,
  environment_id int not null references environments(id),
  old_status text, new_status text not null,
  reason text, user_id int references users(id),
  at timestamptz not null default now()
);
create index if not exists ix_bsl_env on bed_status_log(environment_id, at desc);

create table if not exists services (
  id serial primary key,
  module_id smallint not null references modules(id),
  name text not null,
  default_priority text not null default 'normal' check (default_priority in ('normal','urgente','imediato','critico')),
  color text not null default '#1565C0',
  icon text not null default 'bi-wrench',
  required_fields jsonb not null default '[]'::jsonb,  -- photo_before, photo_after, weight, temperature, items
  items jsonb not null default '[]'::jsonb,            -- itens entregáveis (lavanderia)
  sizes jsonb not null default '[]'::jsonb,
  active boolean not null default true,
  unique (module_id, name)
);

create table if not exists checklist_items (
  id serial primary key,
  category text not null check (category in ('mobiliario','banheiro','piso_paredes','gases_medicinais','iluminacao','climatizacao')),
  label text not null,
  sort smallint not null default 0,
  active boolean not null default true,
  unique (category, label)
);

create table if not exists requests (
  id bigserial primary key,
  environment_id int not null references environments(id),
  module_id smallint not null references modules(id),
  service_id int not null references services(id),
  priority text not null check (priority in ('normal','urgente','imediato','critico')),
  sla_minutes smallint not null,
  status text not null default 'pendente'
    check (status in ('pendente','em_atendimento','aguardando_confirmacao','encerrada','cancelada','bloqueada')),
  assigned_to int references users(id),
  created_by int not null references users(id),
  notes text,
  created_at timestamptz not null default now(),
  accepted_at timestamptz,
  accepted_by int references users(id),
  accept_justification text,
  executed_at timestamptz,
  execution_notes text,
  weight_kg numeric(7,2) check (weight_kg is null or weight_kg >= 0),
  temperature_c numeric(5,1),
  closed_at timestamptz,
  closed_by int references users(id),
  close_reason text,
  check (status not in ('cancelada','bloqueada') or length(trim(coalesce(close_reason,''))) >= 10)
);
create index if not exists ix_req_open on requests(status, module_id) where status in ('pendente','em_atendimento','aguardando_confirmacao');
create index if not exists ix_req_env on requests(environment_id, created_at desc);
create index if not exists ix_req_created on requests(created_at);

create table if not exists request_items (
  id bigserial primary key,
  request_id bigint not null references requests(id) on delete cascade,
  item text not null,
  size text check (size is null or size in ('P','M','G','GG','XG','Infantil')),
  qty_requested int check (qty_requested is null or qty_requested >= 0),
  qty_delivered int check (qty_delivered is null or qty_delivered >= 0),
  zero_justification text,
  check (qty_delivered is distinct from 0 or length(trim(coalesce(zero_justification,''))) >= 10)
);

create table if not exists photos (
  id bigserial primary key,
  request_id bigint references requests(id) on delete cascade,
  inspection_answer_id bigint,
  kind text not null check (kind in ('antes','depois','nao_conformidade','geral')),
  path text not null,
  uploaded_by int references users(id),
  at timestamptz not null default now()
);
create index if not exists ix_photos_req on photos(request_id);

create table if not exists inspections (
  id bigserial primary key,
  environment_id int not null references environments(id),
  inspector_id int not null references users(id),
  request_id bigint references requests(id),
  started_at timestamptz not null default now(),
  finished_at timestamptz,
  result text check (result in ('liberado','bloqueado','refazer')),
  block_reason text,
  conformity_pct numeric(5,2),
  notes text,
  check (result is distinct from 'bloqueado' or length(trim(coalesce(block_reason,''))) >= 10)
);
create index if not exists ix_insp_env on inspections(environment_id, finished_at desc);
create index if not exists ix_insp_fin on inspections(finished_at);

create table if not exists inspection_answers (
  id bigserial primary key,
  inspection_id bigint not null references inspections(id) on delete cascade,
  item_id int not null references checklist_items(id),
  answer text not null check (answer in ('C','NC','NA')),
  note text,
  unique (inspection_id, item_id)
);
alter table photos drop constraint if exists photos_answer_fk;
alter table photos add constraint photos_answer_fk foreign key (inspection_answer_id) references inspection_answers(id) on delete cascade;

create table if not exists pendencies (
  id bigserial primary key,
  environment_id int not null references environments(id),
  category text not null check (category in ('manutencao','pintura','hidraulica','ti','eletrica')),
  description text not null check (length(trim(description)) >= 5),
  status text not null default 'aberta' check (status in ('aberta','em_andamento','resolvida')),
  inspection_id bigint references inspections(id),
  created_by int not null references users(id),
  created_at timestamptz not null default now(),
  resolved_at timestamptz,
  resolved_by int references users(id),
  resolution text
);
create index if not exists ix_pend_env on pendencies(environment_id);

create table if not exists audit_log (
  id bigserial primary key,
  at timestamptz not null default now(),
  user_id int,
  action text not null,
  entity text not null,
  entity_id text,
  data jsonb
);
create index if not exists ix_audit_at on audit_log(at desc);

-- Eventos mínimos para Supabase Realtime (sem dados pessoais)
create table if not exists rt_events (
  id bigserial primary key,
  at timestamptz not null default now(),
  module_id smallint,
  kind text not null,
  ref_id bigint
);
create index if not exists ix_rt_at on rt_events(at);
