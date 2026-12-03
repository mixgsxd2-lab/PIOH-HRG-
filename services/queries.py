"""Consultas de leitura (somente SELECT)."""
from db import query, one

OPEN = ("pendente", "em_atendimento", "aguardando_confirmacao")
PRIO_RANK = "case r.priority when 'critico' then 0 when 'imediato' then 1 when 'urgente' then 2 else 3 end"
NAME = "coalesce(nullif({0}.social_name,''), {0}.full_name)"

REQ_SELECT = f"""
select r.*, e.code env_code, e.sector, e.floor, e.room, e.bed, e.bed_status, s.name service, s.color, s.icon,
  s.required_fields, s.items service_items, s.sizes service_sizes, m.name module, m.slug module_slug,
  {NAME.format('ua')} assignee, {NAME.format('uc')} creator, {NAME.format('ux')} closer,
  extract(epoch from r.created_at)::bigint created_ts,
  extract(epoch from r.created_at + make_interval(mins => r.sla_minutes))::bigint deadline_ts,
  (coalesce(r.executed_at, now()) > r.created_at + make_interval(mins => r.sla_minutes)) sla_late
from requests r join environments e on e.id = r.environment_id join services s on s.id = r.service_id
join modules m on m.id = r.module_id left join users ua on ua.id = r.assigned_to
left join users uc on uc.id = r.created_by left join users ux on ux.id = r.closed_by
"""


def modules():
    return query("select * from modules order by id")


def module_filter(scope, col="r.module_id"):
    """scope None = todos os módulos (admin)."""
    if scope is None:
        return "true", []
    return f"{col} = any(%s::smallint[])", [list(scope)]


def command_board(scope, module=None):
    w, p = module_filter(scope)
    extra = ""
    if module:
        extra, p = " and r.module_id = %s", p + [module]
    return query(REQ_SELECT + f""" where {w}{extra} and (r.status in %s or r.closed_at > now() - interval '8 hours')
        order by (r.status in %s) desc, {PRIO_RANK}, r.created_at limit 300""", p + [OPEN, OPEN])


def operator_queue(user_id, scope):
    w, p = module_filter(scope)
    return query(REQ_SELECT + f""" where {w} and (
        (r.status = 'pendente' and (r.assigned_to is null or r.assigned_to = %s)) or
        (r.status in ('em_atendimento','aguardando_confirmacao') and r.assigned_to = %s))
        order by (r.assigned_to = %s) desc nulls last, {PRIO_RANK}, r.created_at limit 200""",
                 p + [user_id, user_id, user_id])


def request(rid):
    return one(REQ_SELECT + " where r.id = %s", (rid,))


def request_items(rid):
    return query("select * from request_items where request_id = %s order by id", (rid,))


def request_photos(rid):
    return query("select * from photos where request_id = %s order by at", (rid,))


def user_history(user_id, limit=100):
    reqs = query(REQ_SELECT + " where r.accepted_by = %s or r.assigned_to = %s order by r.created_at desc limit %s",
                 (user_id, user_id, limit))
    insps = query("""select i.*, e.code env_code, e.sector from inspections i join environments e on e.id = i.environment_id
        where i.inspector_id = %s order by i.started_at desc limit %s""", (user_id, limit))
    return reqs, insps


def active_services(scope=None):
    w, p = module_filter(scope, "s.module_id")
    return query(f"""select s.*, m.name module, m.slug module_slug from services s join modules m on m.id = s.module_id
        where s.active and {w} order by m.id, s.name""", p)


def operators_by_module():
    return query(f"""select u.id, {NAME.format('u')} name, u.matricula, u.role,
        coalesce(array_agg(um.module_id) filter (where um.module_id is not null), '{{}}') modules
        from users u left join user_modules um on um.user_id = u.id where u.active
        group by u.id order by 2""")


def env_search(q, limit=20, beds_only=False):
    like = f"%{(q or '').strip()}%"
    return query(f"""select id, code, floor, sector, room, bed, bed_status, is_bed from environments
        where active and (code ilike %s or sector ilike %s or room ilike %s or description ilike %s)
        {'and is_bed' if beds_only else ''} order by code limit %s""", (like, like, like, like, limit))


def env_by_token(token):
    return one("select * from environments where qr_token = %s and active", (token,))


def environment(eid):
    return one("select * from environments where id = %s", (eid,))


def checklist(active_only=True):
    return query("select * from checklist_items" + (" where active" if active_only else "") +  " order by array_position(array['mobiliario','banheiro','piso_paredes','gases_medicinais','iluminacao','climatizacao'], category), sort, id")


def beds(sector=None):
    return query("""select e.*, (select count(*) from pendencies p where p.environment_id = e.id and p.status <> 'resolvida') pend
        from environments e where e.active and e.is_bed and (%s::text is null or e.sector = %s)
        order by e.floor, e.sector, e.room, e.bed""", (sector, sector))


def sectors():
    return [r["sector"] for r in query("select distinct sector from environments where active order by 1")]


def env_history(eid):
    insps = query(f"""select i.*, {NAME.format('u')} inspector from inspections i join users u on u.id = i.inspector_id
        where i.environment_id = %s order by i.started_at desc limit 50""", (eid,))
    ncs = query("""select a.inspection_id, c.category, c.label, a.note,
        coalesce(array_agg(p.path) filter (where p.path is not null), '{}') photos
        from inspection_answers a join checklist_items c on c.id = a.item_id left join photos p on p.inspection_answer_id = a.id
        where a.answer = 'NC' and a.inspection_id in (select id from inspections where environment_id = %s order by started_at desc limit 50)
        group by a.id, c.category, c.label, a.note""", (eid,))
    reqs = query(REQ_SELECT + " where r.environment_id = %s order by r.created_at desc limit 50", (eid,))
    log = query(f"""select l.*, {NAME.format('u')} who from bed_status_log l left join users u on u.id = l.user_id
        where l.environment_id = %s order by l.at desc limit 50""", (eid,))
    pend = query("select * from pendencies where environment_id = %s order by created_at desc", (eid,))
    recurring = query("""select c.label, count(*) n from inspection_answers a join checklist_items c on c.id = a.item_id
        join inspections i on i.id = a.inspection_id where i.environment_id = %s and a.answer = 'NC'
        group by c.label having count(*) > 1 order by n desc""", (eid,))
    return dict(inspections=insps, ncs=ncs, requests=reqs, log=log, pendencies=pend, recurring=recurring)


def pendencies(status=None, category=None):
    return query("""select p.*, e.code env_code, e.sector from pendencies p join environments e on e.id = p.environment_id
        where (%s::text is null or p.status = %s) and (%s::text is null or p.category = %s)
        order by p.status = 'resolvida', p.created_at desc limit 500""", (status, status, category, category))


# ---------- Dashboard ----------
def dashboard(days, scope, module=None, sector=None):
    w, p = module_filter(scope)
    base = [days] + p
    mf = " and r.module_id = %s" if module else ""
    sf = " and e.sector = %s" if sector else ""
    extra = ([module] if module else []) + ([sector] if sector else [])
    since = "now() - make_interval(days => %s)"
    kpi = one(f"""select count(*) total,
        count(*) filter (where r.status in ('pendente','em_atendimento','aguardando_confirmacao')) abertas,
        count(*) filter (where r.status = 'pendente') pendentes,
        count(*) filter (where r.sla_late) sla_vencidos,
        round(avg(extract(epoch from r.accepted_at - r.created_at)/60)::numeric, 1) t_resp,
        round(avg(extract(epoch from r.executed_at - r.accepted_at)/60)::numeric, 1) t_exec,
        round(avg(extract(epoch from r.closed_at - r.created_at)/60) filter (where r.status='encerrada')::numeric, 1) t_total
        from (select r.*, (coalesce(r.executed_at, now()) > r.created_at + make_interval(mins => r.sla_minutes)) sla_late
              from requests r join environments e on e.id = r.environment_id
              where r.created_at >= {since} and {w}{mf}{sf}) r""", base + extra)
    sf2 = " and e.sector = %s" if sector else ""
    sp = [days] + ([sector] if sector else [])
    insp = one(f"""select count(*) n, round(avg(conformity_pct), 1) conf,
        count(*) filter (where result = 'bloqueado') bloqueios
        from inspections i join environments e on e.id = i.environment_id where i.finished_at >= {since}{sf2}""", sp)
    by_sector = query(f"""select e.sector, round(avg(i.conformity_pct), 1) conf, count(*) n
        from inspections i join environments e on e.id = i.environment_id where i.finished_at >= {since}{sf2}
        group by e.sector order by conf nulls last""", sp)
    nc = query(f"""select c.category, c.label, count(*) n from inspection_answers a join checklist_items c on c.id = a.item_id
        join inspections i on i.id = a.inspection_id join environments e on e.id = i.environment_id
        where a.answer = 'NC' and i.finished_at >= {since}{sf2} group by c.category, c.label order by n desc limit 12""", sp)
    beds = {r["bed_status"]: r["n"] for r in query(f"""select bed_status, count(*) n from environments e where active and is_bed{sf2.replace(' and', ' and', 1)}
        group by bed_status""", [sector] if sector else [])}
    release = one(f"""select round(avg(extract(epoch from l.at - l.prev_at)/60)::numeric, 1) t_lib from (
        select l.*, lag(l.at) over w prev_at, lag(l.new_status) over w prev_status
        from bed_status_log l join environments e on e.id = l.environment_id where true{sf2}
        window w as (partition by l.environment_id order by l.at)) l
        where l.new_status = 'liberado' and l.prev_status in ('higienizacao','aguardando_checagem') and l.at >= {since}""",
                  ([sector] if sector else []) + [days])
    per_day = query(f"""select to_char(date_trunc('day', r.created_at), 'DD/MM') d, count(*) n,
        count(*) filter (where coalesce(r.executed_at, now()) > r.created_at + make_interval(mins => r.sla_minutes)) late
        from requests r join environments e on e.id = r.environment_id where r.created_at >= {since} and {w}{mf}{sf}
        group by date_trunc('day', r.created_at) order by date_trunc('day', r.created_at)""", base + extra)
    by_module = query("""select m.name, m.color, count(r.id) n from modules m left join requests r on r.module_id = m.id
        and r.created_at >= now() - make_interval(days => %s) group by m.id order by m.id""", [days])
    ranking = query(f"""select u.id, {NAME.format('u')} name, u.matricula,
        count(distinct r.id) filter (where r.status in ('aguardando_confirmacao','encerrada')) execs,
        round(avg(extract(epoch from r.executed_at - r.accepted_at)/60)::numeric, 1) t_exec,
        round(100.0 * count(distinct r.id) filter (where r.executed_at <= r.created_at + make_interval(mins => r.sla_minutes))
              / nullif(count(distinct r.id) filter (where r.executed_at is not null), 0), 1) sla_ok,
        (select count(*) from inspections i where i.inspector_id = u.id and i.finished_at >= now() - make_interval(days => %(d)s)) insps,
        (select round(avg(i.conformity_pct), 1) from inspections i where i.inspector_id = u.id and i.finished_at >= now() - make_interval(days => %(d)s)) conf,
        (select count(*) from requests rb where rb.accepted_by = u.id and rb.status = 'bloqueada'
           and rb.created_at >= now() - make_interval(days => %(d)s)) bloqueadas
        from users u left join requests r on r.accepted_by = u.id and r.created_at >= now() - make_interval(days => %(d)s)
        where u.active and u.role in ('operador','central') group by u.id
        having count(r.id) > 0 or exists(select 1 from inspections i where i.inspector_id = u.id and i.finished_at >= now() - make_interval(days => %(d)s))
        order by execs desc, t_exec nulls last limit 20""", {"d": days})
    return dict(kpi=kpi, insp=insp, by_sector=by_sector, nc=nc, beds=beds, release=release, per_day=per_day,
                by_module=by_module, ranking=ranking)


def report_rows(start, end, sector=None, user_id=None):
    reqs = query(REQ_SELECT + """ where r.created_at >= %s and r.created_at < %s::date + 1
        and (%s::text is null or e.sector = %s) and (%s::int is null or r.accepted_by = %s or r.assigned_to = %s)
        order by r.created_at""", (start, end, sector, sector, user_id, user_id, user_id))
    insps = query(f"""select i.*, e.code env_code, e.sector, {NAME.format('u')} inspector from inspections i
        join environments e on e.id = i.environment_id join users u on u.id = i.inspector_id
        where i.started_at >= %s and i.started_at < %s::date + 1 and (%s::text is null or e.sector = %s)
        and (%s::int is null or i.inspector_id = %s) order by i.started_at""", (start, end, sector, sector, user_id, user_id))
    return reqs, insps
