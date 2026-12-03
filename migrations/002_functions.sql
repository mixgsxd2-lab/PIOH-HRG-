-- PIOH-HRG · 002 · RPCs, triggers e regras de negócio (schema app, não exposto ao PostgREST)
create schema if not exists app;

create or replace function app.err(msg text) returns void language plpgsql as $$
begin raise exception using errcode = 'P0001', message = msg; end $$;

create or replace function app.sla(p text) returns smallint language sql immutable as $$
  select case p when 'critico' then 5 when 'imediato' then 10 when 'urgente' then 20 else 30 end::smallint $$;

-- Valida usuário ativo e retorna perfil
create or replace function app.role_of(p_user int) returns text language plpgsql as $$
declare r text;
begin
  select role into r from users where id = p_user and active;
  if r is null then perform app.err('Usuário inativo ou inexistente.'); end if;
  perform set_config('app.user_id', p_user::text, true);
  return r;
end $$;

create or replace function app.require_role(p_user int, variadic roles text[]) returns text language plpgsql as $$
declare r text := app.role_of(p_user);
begin
  if not (r = any(roles)) then perform app.err('Permissão negada.'); end if;
  return r;
end $$;

create or replace function app.has_module(p_user int, p_module smallint) returns boolean language sql stable as $$
  select exists(select 1 from users u where u.id = p_user and u.active and
    (u.role = 'admin' or exists(select 1 from user_modules m where m.user_id = u.id and m.module_id = p_module))) $$;

create or replace function app.module_slug(p_module smallint) returns text language sql stable as $$
  select slug from modules where id = p_module $$;

-- Altera status do leito com log
create or replace function app.set_bed_status(p_user int, p_env int, p_status text, p_reason text) returns void language plpgsql as $$
declare cur text;
begin
  select bed_status into cur from environments where id = p_env for update;
  if cur is null then perform app.err('Ambiente não encontrado.'); end if;
  if cur = p_status then return; end if;
  update environments set bed_status = p_status, status_changed_at = now() where id = p_env;
  insert into bed_status_log(environment_id, old_status, new_status, reason, user_id) values (p_env, cur, p_status, p_reason, p_user);
end $$;

-- Mudança manual de status do leito (central/admin). Bloqueio e desbloqueio exigem justificativa.
create or replace function app.change_bed_status(p_user int, p_env int, p_status text, p_reason text) returns void language plpgsql as $$
declare cur text;
begin
  perform app.require_role(p_user, 'admin', 'central');
  select bed_status into cur from environments where id = p_env;
  if (cur = 'bloqueado' or p_status = 'bloqueado') and length(trim(coalesce(p_reason,''))) < 10 then
    perform app.err('Bloqueio/desbloqueio exige justificativa de no mínimo 10 caracteres.');
  end if;
  perform app.set_bed_status(p_user, p_env, p_status, nullif(trim(p_reason),''));
end $$;

-- ===== Solicitações =====
create or replace function app.create_request(p_user int, p_env int, p_service int, p_priority text,
  p_assigned int, p_notes text, p_items jsonb) returns bigint language plpgsql as $$
declare s services; e environments; rid bigint; it jsonb;
begin
  perform app.require_role(p_user, 'admin', 'central');
  select * into s from services where id = p_service and active;
  if s.id is null then perform app.err('Serviço inválido ou inativo.'); end if;
  select * into e from environments where id = p_env and active for update;
  if e.id is null then perform app.err('Ambiente inválido ou inativo.'); end if;
  if e.bed_status = 'bloqueado' then perform app.err('Leito bloqueado: desbloqueie com justificativa antes de criar solicitações.'); end if;
  if p_priority not in ('normal','urgente','imediato','critico') then perform app.err('Prioridade inválida.'); end if;
  if p_assigned is not null and not app.has_module(p_assigned, s.module_id) then
    perform app.err('O responsável não está ativo ou não pertence ao módulo do serviço.');
  end if;
  insert into requests(environment_id, module_id, service_id, priority, sla_minutes, assigned_to, created_by, notes)
  values (p_env, s.module_id, s.id, p_priority, app.sla(p_priority), p_assigned, p_user, nullif(trim(p_notes),''))
  returning id into rid;
  for it in select * from jsonb_array_elements(coalesce(p_items,'[]'::jsonb)) loop
    insert into request_items(request_id, item, size, qty_requested)
    values (rid, it->>'item', nullif(it->>'size',''), nullif(it->>'qty_requested','')::int);
  end loop;
  if app.module_slug(s.module_id) = 'higienizacao' and e.is_bed then
    perform app.set_bed_status(p_user, p_env, 'higienizacao', 'Solicitação #' || rid);
  end if;
  return rid;
end $$;

create or replace function app.assign_request(p_user int, p_req bigint, p_assignee int) returns void language plpgsql as $$
declare r requests;
begin
  perform app.require_role(p_user, 'admin', 'central');
  select * into r from requests where id = p_req for update;
  if r.status <> 'pendente' then perform app.err('Só é possível atribuir solicitações pendentes.'); end if;
  if p_assignee is not null and not app.has_module(p_assignee, r.module_id) then
    perform app.err('O responsável não pertence ao módulo.');
  end if;
  update requests set assigned_to = p_assignee where id = p_req;
end $$;

create or replace function app.accept_request(p_user int, p_req bigint, p_just text) returns void language plpgsql as $$
declare r requests;
begin
  perform app.role_of(p_user);
  select * into r from requests where id = p_req for update;
  if r.id is null then perform app.err('Solicitação não encontrada.'); end if;
  if r.status <> 'pendente' then perform app.err('Solicitação não está pendente.'); end if;
  if r.assigned_to is not null and r.assigned_to <> p_user then perform app.err('Solicitação atribuída a outro colaborador.'); end if;
  if not app.has_module(p_user, r.module_id) then perform app.err('Você não pertence ao módulo desta solicitação.'); end if;
  if now() - r.created_at > interval '10 minutes' and length(trim(coalesce(p_just,''))) < 10 then
    perform app.err('Aceite após 10 minutos exige justificativa (mín. 10 caracteres).');
  end if;
  update requests set status = 'em_atendimento', accepted_at = now(), accepted_by = p_user,
    assigned_to = p_user, accept_justification = nullif(trim(p_just),'') where id = p_req;
end $$;

create or replace function app.add_photo(p_user int, p_req bigint, p_answer bigint, p_kind text, p_path text) returns bigint language plpgsql as $$
declare pid bigint; r requests;
begin
  perform app.role_of(p_user);
  if p_req is not null then
    select * into r from requests where id = p_req;
    if r.status <> 'em_atendimento' or r.assigned_to <> p_user then perform app.err('Fotos só podem ser anexadas pelo responsável durante o atendimento.'); end if;
  end if;
  insert into photos(request_id, inspection_answer_id, kind, path, uploaded_by) values (p_req, p_answer, p_kind, p_path, p_user) returning id into pid;
  return pid;
end $$;

-- Operador finaliza execução: valida campos obrigatórios do serviço
create or replace function app.finish_execution(p_user int, p_req bigint, p_notes text, p_weight numeric,
  p_temp numeric, p_items jsonb) returns void language plpgsql as $$
declare r requests; s services; e environments; it jsonb; req jsonb; n int;
begin
  perform app.role_of(p_user);
  select * into r from requests where id = p_req for update;
  if r.id is null then perform app.err('Solicitação não encontrada.'); end if;
  if r.status <> 'em_atendimento' then perform app.err('Solicitação não está em atendimento.'); end if;
  if r.assigned_to <> p_user then perform app.err('Somente o responsável pode finalizar a execução.'); end if;
  select * into s from services where id = r.service_id;
  req := s.required_fields;
  if req ? 'photo_before' and not exists(select 1 from photos where request_id = p_req and kind = 'antes') then
    perform app.err('Foto "antes" obrigatória.'); end if;
  if req ? 'photo_after' and not exists(select 1 from photos where request_id = p_req and kind = 'depois') then
    perform app.err('Foto "depois" obrigatória.'); end if;
  if req ? 'weight' and p_weight is null then perform app.err('Peso obrigatório.'); end if;
  if req ? 'temperature' and p_temp is null then perform app.err('Temperatura obrigatória.'); end if;
  if req ? 'items' then
    if jsonb_array_length(coalesce(p_items,'[]'::jsonb)) = 0 then perform app.err('Informe os itens entregues.'); end if;
    delete from request_items where request_id = p_req;
    for it in select * from jsonb_array_elements(p_items) loop
      if nullif(it->>'qty_delivered','') is null then perform app.err('Quantidade entregue obrigatória em todos os itens.'); end if;
      if (it->>'qty_delivered')::int = 0 and length(trim(coalesce(it->>'zero_justification',''))) < 10 then
        perform app.err('Quantidade zero exige justificativa (mín. 10 caracteres).'); end if;
      if nullif(it->>'size','') is not null and not (s.sizes ? coalesce(it->>'size','')) then
        perform app.err('Tamanho inválido para o item ' || coalesce(it->>'item','')); end if;
      insert into request_items(request_id, item, size, qty_requested, qty_delivered, zero_justification)
      values (p_req, it->>'item', nullif(it->>'size',''), nullif(it->>'qty_requested','')::int,
              (it->>'qty_delivered')::int, nullif(trim(it->>'zero_justification'),''));
    end loop;
  end if;
  update requests set status = 'aguardando_confirmacao', executed_at = now(), execution_notes = nullif(trim(p_notes),''),
    weight_kg = p_weight, temperature_c = p_temp where id = p_req;
  select * into e from environments where id = r.environment_id;
  if app.module_slug(r.module_id) = 'higienizacao' and e.is_bed and e.bed_status = 'higienizacao' then
    perform app.set_bed_status(p_user, e.id, 'aguardando_checagem', 'Higienização executada #' || p_req);
  end if;
end $$;

create or replace function app.confirm_request(p_user int, p_req bigint) returns void language plpgsql as $$
declare r requests;
begin
  perform app.require_role(p_user, 'admin', 'central');
  select * into r from requests where id = p_req for update;
  if r.status <> 'aguardando_confirmacao' then perform app.err('Só é possível encerrar solicitações aguardando confirmação.'); end if;
  update requests set status = 'encerrada', closed_at = now(), closed_by = p_user where id = p_req;
end $$;

create or replace function app.close_request(p_user int, p_req bigint, p_status text, p_reason text) returns void language plpgsql as $$
declare r requests;
begin
  perform app.require_role(p_user, 'admin', 'central');
  if p_status not in ('cancelada','bloqueada') then perform app.err('Status inválido.'); end if;
  if length(trim(coalesce(p_reason,''))) < 10 then perform app.err('Justificativa obrigatória (mín. 10 caracteres).'); end if;
  select * into r from requests where id = p_req for update;
  if r.status not in ('pendente','em_atendimento','aguardando_confirmacao') then perform app.err('Solicitação já finalizada.'); end if;
  update requests set status = p_status, closed_at = now(), closed_by = p_user, close_reason = trim(p_reason) where id = p_req;
end $$;

-- Guarda de transições (vale mesmo para SQL direto)
create or replace function app.trg_requests_guard() returns trigger language plpgsql as $$
begin
  if tg_op = 'INSERT' then
    if exists(select 1 from environments where id = new.environment_id and bed_status = 'bloqueado') then
      perform app.err('Leito bloqueado não recebe solicitações.'); end if;
    if new.status <> 'pendente' then perform app.err('Solicitação deve nascer pendente.'); end if;
    return new;
  end if;
  if old.status in ('encerrada','cancelada','bloqueada') then perform app.err('Solicitação finalizada não pode ser alterada.'); end if;
  if new.status <> old.status and not (
     (old.status = 'pendente' and new.status in ('em_atendimento','cancelada','bloqueada')) or
     (old.status = 'em_atendimento' and new.status in ('aguardando_confirmacao','cancelada','bloqueada')) or
     (old.status = 'aguardando_confirmacao' and new.status in ('encerrada','cancelada','bloqueada'))) then
    perform app.err('Transição de status inválida: ' || old.status || ' → ' || new.status);
  end if;
  return new;
end $$;
drop trigger if exists requests_guard on requests;
create trigger requests_guard before insert or update on requests for each row execute function app.trg_requests_guard();

create or replace function app.trg_rt_event() returns trigger language plpgsql as $$
begin
  insert into rt_events(module_id, kind, ref_id) values (new.module_id, 'request:' || new.status, new.id);
  delete from rt_events where at < now() - interval '1 day';
  return null;
end $$;
drop trigger if exists requests_rt on requests;
create trigger requests_rt after insert or update of status, assigned_to on requests for each row execute function app.trg_rt_event();

-- ===== Inspeções =====
create or replace function app.submit_inspection(p_user int, p_env int, p_request bigint, p_answers jsonb,
  p_result text, p_block_reason text, p_notes text, p_pendencies jsonb) returns bigint language plpgsql as $$
declare iid bigint; aid bigint; a jsonb; c int := 0; nc int := 0; pct numeric; e environments; pd jsonb; ph text;
begin
  perform app.role_of(p_user);
  if not app.has_module(p_user, (select id from modules where slug = 'higienizacao'))
     and not app.has_module(p_user, (select id from modules where slug = 'hotelaria')) then
    perform app.err('Inspeções exigem módulo Hotelaria ou Higienização.'); end if;
  select * into e from environments where id = p_env and active for update;
  if e.id is null then perform app.err('Ambiente inválido.'); end if;
  if p_result not in ('liberado','bloqueado','refazer') then perform app.err('Resultado inválido.'); end if;
  if p_result = 'bloqueado' and length(trim(coalesce(p_block_reason,''))) < 10 then
    perform app.err('Bloqueio exige motivo (mín. 10 caracteres).'); end if;
  if jsonb_array_length(coalesce(p_answers,'[]'::jsonb)) = 0 then perform app.err('Checklist vazio.'); end if;
  insert into inspections(environment_id, inspector_id, request_id, result, block_reason, notes, finished_at)
  values (p_env, p_user, p_request, p_result, nullif(trim(p_block_reason),''), nullif(trim(p_notes),''), now()) returning id into iid;
  for a in select * from jsonb_array_elements(p_answers) loop
    if a->>'answer' not in ('C','NC','NA') then perform app.err('Resposta inválida.'); end if;
    if a->>'answer' = 'NC' and jsonb_array_length(coalesce(a->'photos','[]'::jsonb)) = 0 then
      perform app.err('Não conformidade exige foto.'); end if;
    insert into inspection_answers(inspection_id, item_id, answer, note)
    values (iid, (a->>'item_id')::int, a->>'answer', nullif(trim(a->>'note'),'')) returning id into aid;
    for ph in select jsonb_array_elements_text(coalesce(a->'photos','[]'::jsonb)) loop
      insert into photos(inspection_answer_id, kind, path, uploaded_by) values (aid, 'nao_conformidade', ph, p_user);
    end loop;
    if a->>'answer' = 'C' then c := c + 1; elsif a->>'answer' = 'NC' then nc := nc + 1; end if;
  end loop;
  pct := case when c + nc = 0 then null else round(c * 100.0 / (c + nc), 2) end;
  update inspections set conformity_pct = pct where id = iid;
  for pd in select * from jsonb_array_elements(coalesce(p_pendencies,'[]'::jsonb)) loop
    insert into pendencies(environment_id, category, description, inspection_id, created_by)
    values (p_env, pd->>'category', pd->>'description', iid, p_user);
  end loop;
  if e.is_bed then
    perform app.set_bed_status(p_user, p_env,
      case p_result when 'liberado' then 'liberado' when 'bloqueado' then 'bloqueado' else 'higienizacao' end,
      coalesce(nullif(trim(p_block_reason),''), 'Inspeção #' || iid));
  end if;
  insert into rt_events(module_id, kind, ref_id) values (null, 'inspection:' || p_result, iid);
  return iid;
end $$;

-- ===== Pendências =====
create or replace function app.pendency_update(p_user int, p_id bigint, p_status text, p_resolution text) returns void language plpgsql as $$
begin
  perform app.require_role(p_user, 'admin', 'central');
  if p_status = 'resolvida' and length(trim(coalesce(p_resolution,''))) < 5 then perform app.err('Descreva a resolução.'); end if;
  update pendencies set status = p_status,
    resolved_at = case when p_status = 'resolvida' then now() end,
    resolved_by = case when p_status = 'resolvida' then p_user end,
    resolution = nullif(trim(p_resolution),'') where id = p_id;
end $$;

-- ===== Colaboradores =====
create or replace function app.terminate_user(p_user int, p_target int, p_date date, p_reason text) returns void language plpgsql as $$
begin
  perform app.require_role(p_user, 'admin');
  if p_user = p_target then perform app.err('Não é possível desligar a si mesmo.'); end if;
  if length(trim(coalesce(p_reason,''))) < 10 then perform app.err('Motivo obrigatório (mín. 10 caracteres).'); end if;
  update users set active = false, terminated_at = coalesce(p_date, current_date), termination_reason = trim(p_reason) where id = p_target;
  update requests set assigned_to = null where assigned_to = p_target and status = 'pendente';
end $$;

create or replace function app.reactivate_user(p_user int, p_target int) returns void language plpgsql as $$
begin
  perform app.require_role(p_user, 'admin');
  update users set active = true, terminated_at = null, termination_reason = null, failed_logins = 0, locked_until = null where id = p_target;
end $$;

-- ===== Auditoria genérica =====
create or replace function app.trg_audit() returns trigger language plpgsql as $$
declare d jsonb; eid text;
begin
  if tg_op = 'DELETE' then d := to_jsonb(old); else d := to_jsonb(new); end if;
  d := d - 'password_hash';
  if tg_op = 'UPDATE' then
    d := jsonb_build_object('new', d, 'old', to_jsonb(old) - 'password_hash');
    if (d->'new') = (d->'old') then return null; end if;
  end if;
  eid := coalesce(d->>'id', d#>>'{new,id}');
  insert into audit_log(user_id, action, entity, entity_id, data)
  values (nullif(current_setting('app.user_id', true),'')::int, lower(tg_op), tg_table_name, eid, d);
  return null;
end $$;

do $$ declare t text; begin
  foreach t in array array['users','user_modules','companies','environments','services','checklist_items','requests',
    'request_items','inspections','pendencies','photos'] loop
    execute format('drop trigger if exists audit on %I', t);
    execute format('create trigger audit after insert or update or delete on %I for each row execute function app.trg_audit()', t);
  end loop;
end $$;
