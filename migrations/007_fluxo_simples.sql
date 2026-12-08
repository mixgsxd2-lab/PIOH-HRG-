-- Simplificação do fluxo:
-- * o operador concluir encerra a solicitação (sem etapa "aguardando confirmação da central");
-- * aceite após 10 minutos não exige mais justificativa (o atraso continua registrado pelos horários).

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
     (old.status = 'em_atendimento' and new.status in ('aguardando_confirmacao','encerrada','cancelada','bloqueada')) or
     (old.status = 'aguardando_confirmacao' and new.status in ('encerrada','cancelada','bloqueada'))) then
    perform app.err('Transição de status inválida: ' || old.status || ' → ' || new.status);
  end if;
  return new;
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
  update requests set status = 'em_atendimento', accepted_at = now(), accepted_by = p_user,
    assigned_to = p_user, accept_justification = nullif(trim(p_just),'') where id = p_req;
end $$;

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
  update requests set status = 'encerrada', executed_at = now(), closed_at = now(), closed_by = p_user,
    execution_notes = nullif(trim(p_notes),''), weight_kg = p_weight, temperature_c = p_temp where id = p_req;
  select * into e from environments where id = r.environment_id;
  if app.module_slug(r.module_id) = 'higienizacao' and e.is_bed and e.bed_status = 'higienizacao' then
    perform app.set_bed_status(p_user, e.id, 'aguardando_checagem', 'Higienização executada #' || p_req);
  end if;
end $$;

update requests set status = 'encerrada', closed_at = coalesce(closed_at, executed_at, now())
  where status = 'aguardando_confirmacao';
