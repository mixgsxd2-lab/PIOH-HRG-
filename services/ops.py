"""Único ponto de mutação do sistema. Toda escrita passa por aqui, em transação, via RPCs do schema app."""
import json
import psycopg2
import psycopg2.extras
from psycopg2 import errorcodes
from werkzeug.security import generate_password_hash
from db import transaction

USER_FIELDS = ("matricula", "full_name", "social_name", "cpf", "bond", "company_id", "sector", "job_title",
               "admission_date", "role")


class OpsError(Exception):
    pass


def _translate(e):
    code = getattr(e, "pgcode", None)
    msg = e.diag.message_primary if getattr(e, "diag", None) and e.diag.message_primary else str(e)
    if code == "P0001":
        return OpsError(msg)
    if code == errorcodes.UNIQUE_VIOLATION:
        return OpsError("Registro duplicado: " + (e.diag.constraint_name or ""))
    if code == errorcodes.CHECK_VIOLATION:
        return OpsError("Dados inválidos (" + (e.diag.constraint_name or "regra") + ").")
    if code == errorcodes.FOREIGN_KEY_VIOLATION:
        return OpsError("Referência inválida.")
    if code in (errorcodes.INVALID_TEXT_REPRESENTATION, errorcodes.INVALID_DATETIME_FORMAT, errorcodes.NUMERIC_VALUE_OUT_OF_RANGE):
        return OpsError("Formato de dado inválido.")
    return None


def _run(user_id, fn):
    try:
        with transaction(user_id) as cur:
            return fn(cur)
    except psycopg2.Error as e:
        t = _translate(e)
        if t:
            raise t from None
        raise


def rpc(user_id, name, *args):
    args = (user_id,) + args
    ph = ",".join(["%s"] * len(args))
    args = [json.dumps(a) if isinstance(a, (list, dict)) else a for a in args]

    def f(cur):
        cur.execute(f"select app.{name}({ph}) as r", args)
        return cur.fetchone()["r"]
    return _run(user_id, f)


def _nz(v):
    v = v.strip() if isinstance(v, str) else v
    return v if v not in ("", None) else None


def valid_cpf(cpf):
    d = [int(c) for c in cpf]
    if len(d) != 11 or len(set(d)) == 1:
        return False
    for n in (9, 10):
        s = sum(d[i] * (n + 1 - i) for i in range(n)) * 10 % 11 % 10
        if s != d[n]:
            return False
    return True


# ---------- Colaboradores ----------
def save_user(actor, data, modules, user_id=None):
    vals = {k: _nz(data.get(k)) for k in USER_FIELDS}
    if vals["cpf"]:
        vals["cpf"] = "".join(c for c in vals["cpf"] if c.isdigit())
        if not valid_cpf(vals["cpf"]):
            raise OpsError("CPF inválido.")
    if not vals["matricula"] or not vals["full_name"]:
        raise OpsError("Matrícula e nome completo são obrigatórios.")
    vals["bond"] = vals["bond"] or "clt"
    vals["role"] = vals["role"] or "operador"

    def f(cur):
        if user_id:
            sets = ",".join(f"{k}=%s" for k in USER_FIELDS)
            cur.execute(f"update users set {sets} where id=%s returning id", [vals[k] for k in USER_FIELDS] + [user_id])
            uid = cur.fetchone()["id"]
        else:
            cols = ",".join(USER_FIELDS)
            cur.execute(f"insert into users({cols}) values ({','.join(['%s'] * len(USER_FIELDS))}) returning id",
                        [vals[k] for k in USER_FIELDS])
            uid = cur.fetchone()["id"]
        cur.execute("delete from user_modules where user_id=%s and not (module_id = any(%s::smallint[]))", (uid, modules))
        cur.execute("insert into user_modules(user_id, module_id) select %s, unnest(%s::smallint[]) on conflict do nothing",
                    (uid, modules))
        return uid
    return _run(actor, f)


def set_password(actor, user_id, password):
    if len(password or "") < 8:
        raise OpsError("A credencial deve ter no mínimo 8 caracteres.")
    h = generate_password_hash(password)
    return _run(actor, lambda cur: cur.execute(
        "update users set password_hash=%s, failed_logins=0, locked_until=null where id=%s", (h, user_id)))


def terminate_user(actor, target, date, reason):
    rpc(actor, "terminate_user", target, _nz(date), reason)


def reactivate_user(actor, target):
    rpc(actor, "reactivate_user", target)


def register_login(user_id, ok):
    def f(cur):
        if ok:
            cur.execute("update users set failed_logins=0, locked_until=null where id=%s", (user_id,))
        else:
            cur.execute("""update users set failed_logins = failed_logins + 1,
                locked_until = case when failed_logins + 1 >= 5 then now() + interval '15 minutes' end
                where id=%s""", (user_id,))
            cur.execute("insert into audit_log(user_id, action, entity, entity_id) values (%s,'login_fail','users',%s)",
                        (user_id, str(user_id)))
    _run(None, f)


# ---------- Cadastros simples ----------
def save_company(actor, data, cid=None):
    name, kind, cnpj = _nz(data.get("name")), data.get("kind"), _nz(data.get("cnpj"))
    if not name:
        raise OpsError("Nome obrigatório.")
    if cid:
        return _run(actor, lambda cur: cur.execute("update companies set name=%s, kind=%s, cnpj=%s where id=%s",
                                                   (name, kind, cnpj, cid)))
    return _run(actor, lambda cur: cur.execute("insert into companies(name, kind, cnpj) values (%s,%s,%s)", (name, kind, cnpj)))


def toggle_active(actor, table, rid):
    if table not in ("companies", "services", "checklist_items", "environments"):
        raise OpsError("Tabela inválida.")
    _run(actor, lambda cur: cur.execute(f"update {table} set active = not active where id=%s", (rid,)))


def env_code(floor, sector, room, bed):
    return "-".join(p.strip().upper().replace(" ", "") for p in (floor, sector, room or "", bed or "") if p and p.strip())


def save_environment(actor, data, eid=None):
    f_, s_, r_, b_ = (_nz(data.get(k)) for k in ("floor", "sector", "room", "bed"))
    if not f_ or not s_:
        raise OpsError("Andar e setor são obrigatórios.")
    code = _nz(data.get("code")) or env_code(f_, s_, r_, b_)
    desc = _nz(data.get("description"))
    if eid:
        return _run(actor, lambda cur: cur.execute(
            "update environments set floor=%s, sector=%s, room=%s, bed=%s, code=%s, description=%s where id=%s",
            (f_, s_, r_, b_, code, desc, eid)))
    return _run(actor, lambda cur: cur.execute(
        "insert into environments(floor, sector, room, bed, code, description) values (%s,%s,%s,%s,%s,%s)",
        (f_, s_, r_, b_, code, desc)))


def bulk_environments(actor, floor, sector, rooms, beds):
    """rooms: '101-130' ou '101,102'; beds: 'A,B' (vazio = só quarto)."""
    room_list = []
    for part in (rooms or "").split(","):
        part = part.strip()
        if "-" in part:
            a, b = part.split("-", 1)
            if not (a.strip().isdigit() and b.strip().isdigit()) or int(b) < int(a) or int(b) - int(a) > 500:
                raise OpsError("Intervalo de quartos inválido.")
            room_list += [str(n) for n in range(int(a), int(b) + 1)]
        elif part:
            room_list.append(part)
    bed_list = [b.strip() for b in (beds or "").split(",") if b.strip()] or [None]
    if not floor or not sector or not room_list:
        raise OpsError("Informe andar, setor e quartos.")
    rows = [(floor, sector, r, b, env_code(floor, sector, r, b)) for r in room_list for b in bed_list]

    def f(cur):
        psycopg2.extras.execute_values(cur, """insert into environments(floor, sector, room, bed, code) values %s
            on conflict (code) do nothing""", rows, page_size=1000)
        return cur.rowcount
    return _run(actor, f)


def save_checklist_item(actor, data, iid=None):
    cat, label, sort = data.get("category"), _nz(data.get("label")), int(data.get("sort") or 0)
    if not label:
        raise OpsError("Descrição obrigatória.")
    if iid:
        return _run(actor, lambda cur: cur.execute("update checklist_items set category=%s, label=%s, sort=%s where id=%s",
                                                   (cat, label, sort, iid)))
    return _run(actor, lambda cur: cur.execute("insert into checklist_items(category, label, sort) values (%s,%s,%s)",
                                               (cat, label, sort)))


def save_service(actor, data, required, sizes, sid=None):
    items = [i.strip() for i in (data.get("items") or "").splitlines() if i.strip()]
    vals = (int(data["module_id"]), _nz(data.get("name")), data.get("default_priority") or "normal",
            data.get("color") or "#1565C0", _nz(data.get("icon")) or "bi-wrench",
            json.dumps(required), json.dumps(items), json.dumps(sizes))
    if not vals[1]:
        raise OpsError("Nome obrigatório.")
    if "items" in required and not items:
        raise OpsError("Serviço com itens obrigatórios precisa de lista de itens.")
    if sid:
        return _run(actor, lambda cur: cur.execute("""update services set module_id=%s, name=%s, default_priority=%s,
            color=%s, icon=%s, required_fields=%s, items=%s, sizes=%s where id=%s""", vals + (sid,)))
    return _run(actor, lambda cur: cur.execute("""insert into services(module_id, name, default_priority, color, icon,
        required_fields, items, sizes) values (%s,%s,%s,%s,%s,%s,%s,%s)""", vals))


def create_pendency(actor, env_id, category, description):
    _run(actor, lambda cur: cur.execute(
        "insert into pendencies(environment_id, category, description, created_by) values (%s,%s,%s,%s)",
        (env_id, category, (description or "").strip(), actor)))


def update_pendency(actor, pid, status, resolution):
    rpc(actor, "pendency_update", pid, status, resolution)


# ---------- Operação ----------
def create_request(actor, env_id, service_id, priority, assigned, notes, items):
    return rpc(actor, "create_request", env_id, service_id, priority, assigned, notes, items)


def assign_request(actor, rid, assignee):
    rpc(actor, "assign_request", rid, assignee)


def accept_request(actor, rid, justification):
    rpc(actor, "accept_request", rid, justification)


def add_request_photo(actor, rid, kind, path):
    return rpc(actor, "add_photo", rid, None, kind, path)


def finish_execution(actor, rid, notes, weight, temp, items):
    rpc(actor, "finish_execution", rid, notes, weight, temp, items)


def confirm_request(actor, rid):
    rpc(actor, "confirm_request", rid)


def close_request(actor, rid, status, reason):
    rpc(actor, "close_request", rid, status, reason)


def change_bed_status(actor, env_id, status, reason):
    rpc(actor, "change_bed_status", env_id, status, reason)


def submit_inspection(actor, env_id, request_id, answers, result, block_reason, notes, pendencies):
    return rpc(actor, "submit_inspection", env_id, request_id, answers, result, block_reason, notes, pendencies)
