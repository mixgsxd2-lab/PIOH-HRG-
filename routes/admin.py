import datetime
from flask import Blueprint, render_template, request, redirect, url_for, flash, g, Response, abort
import segno
from auth import login_required
from db import query, one
from services import ops, queries, reports

bp = Blueprint("admin", __name__, url_prefix="/admin")
REQUIRED = ["items", "photo_before", "photo_after", "weight", "temperature"]


def _do(fn, ok_msg, *a):
    try:
        r = fn(g.user["id"], *a)
        flash(ok_msg, "ok")
        return r
    except ops.OpsError as e:
        flash(str(e), "error")
        return False


@bp.before_request
@login_required("admin")
def guard():
    pass


@bp.route("/")
def index():
    c = one("""select (select count(*) from users where active) users_on, (select count(*) from users where not active) users_off,
        (select count(*) from environments where active) envs, (select count(*) from services where active) services,
        (select count(*) from companies where active) companies, (select count(*) from checklist_items where active) n_items,
        (select count(*) from pendencies where status <> 'resolvida') pend,
        (select count(*) from users where active and password_hash is null) sem_cred""")
    audit = query("""select a.*, coalesce(nullif(u.social_name,''), u.full_name) who from audit_log a
        left join users u on u.id = a.user_id order by a.at desc limit 30""")
    return render_template("admin/index.html", c=c, audit=audit)


# ----- Colaboradores -----
@bp.route("/colaboradores")
def users():
    st = request.args.get("st", "ativos")
    rows = query("""select u.*, c.name company, coalesce(array_agg(m.name order by m.id) filter (where m.id is not null), '{}') mods
        from users u left join companies c on c.id = u.company_id left join user_modules um on um.user_id = u.id
        left join modules m on m.id = um.module_id where u.active = %s group by u.id, c.name order by u.full_name""",
                 (st != "desligados",))
    return render_template("admin/users.html", rows=rows, st=st)


@bp.route("/colaboradores/novo", methods=["GET", "POST"])
@bp.route("/colaboradores/<int:uid>", methods=["GET", "POST"])
def user_form(uid=None):
    if request.method == "POST":
        mods = [int(m) for m in request.form.getlist("modules")]
        new_id = _do(ops.save_user, "Colaborador salvo.", request.form, mods, uid)
        if new_id:
            if request.form.get("password"):
                _do(ops.set_password, "Credencial definida.", new_id, request.form["password"])
            return redirect(url_for("admin.user_form", uid=new_id))
    u = one("select * from users where id = %s", (uid,)) if uid else None
    if uid and not u:
        abort(404)
    mods = [r["module_id"] for r in query("select module_id from user_modules where user_id = %s", (uid,))] if uid else []
    return render_template("admin/user_form.html", u=u, form=request.form if request.method == "POST" else None,
                           user_mods=mods, modules=queries.modules(),
                           companies=query("select * from companies where active order by name"))


@bp.post("/colaboradores/<int:uid>/desligar")
def user_terminate(uid):
    _do(ops.terminate_user, "Colaborador desligado; acesso revogado.", uid, request.form.get("date"), request.form.get("reason"))
    return redirect(url_for("admin.user_form", uid=uid))


@bp.post("/colaboradores/<int:uid>/reativar")
def user_reactivate(uid):
    _do(ops.reactivate_user, "Colaborador reativado.", uid)
    return redirect(url_for("admin.user_form", uid=uid))


@bp.post("/colaboradores/<int:uid>/credencial")
def user_password(uid):
    _do(ops.set_password, "Credencial redefinida.", uid, request.form.get("password"))
    return redirect(url_for("admin.user_form", uid=uid))


# ----- Empresas / cooperativas -----
@bp.route("/empresas", methods=["GET", "POST"])
def companies():
    if request.method == "POST":
        _do(ops.save_company, "Empresa salva.", request.form, request.form.get("id", type=int))
        return redirect(url_for("admin.companies"))
    rows = query("""select c.*, (select count(*) from users u where u.company_id = c.id and u.active) n
        from companies c order by c.active desc, c.name""")
    return render_template("admin/companies.html", rows=rows, edit=one("select * from companies where id = %s",
                                                                        (request.args.get("edit", type=int),)))


@bp.post("/toggle/<table>/<int:rid>")
def toggle(table, rid):
    _do(ops.toggle_active, "Status alterado.", table, rid)
    return redirect(request.referrer or url_for("admin.index"))


# ----- Ambientes -----
@bp.route("/ambientes", methods=["GET", "POST"])
def environments():
    if request.method == "POST":
        if request.form.get("mode") == "bulk":
            n = _do(ops.bulk_environments, "Ambientes criados.", request.form.get("floor"), request.form.get("sector"),
                    request.form.get("rooms"), request.form.get("beds"))
            if n is not False:
                flash(f"{n} novo(s) ambiente(s).", "ok")
        else:
            _do(ops.save_environment, "Ambiente salvo.", request.form, request.form.get("id", type=int))
        return redirect(url_for("admin.environments", q=request.args.get("q", "")))
    q, sector = request.args.get("q", ""), request.args.get("sector") or None
    page = max(request.args.get("p", 1, type=int), 1)
    like = f"%{q}%"
    rows = query("""select e.*, count(*) over() total from environments e
        where (code ilike %s or coalesce(description,'') ilike %s) and (%s::text is null or sector = %s)
        order by e.floor, e.sector, e.room, e.bed limit 60 offset %s""", (like, like, sector, sector, (page - 1) * 60))
    return render_template("admin/environments.html", rows=rows, q=q, sector=sector, page=page,
                           total=rows[0]["total"] if rows else 0, sectors=queries.sectors(),
                           edit=one("select * from environments where id = %s", (request.args.get("edit", type=int),)))


@bp.route("/ambientes/qrcodes")
def qrcodes():
    sector = request.args.get("sector") or None
    rows = query("""select id, code, floor, sector, room, bed, qr_token from environments where active
        and (%s::text is null or sector = %s) order by floor, sector, room, bed""", (sector, sector))
    for r in rows:
        r["svg"] = segno.make(r["qr_token"], error="m").svg_inline(scale=4, dark="#0B1F3A", light="#ffffff")
    return render_template("admin/qrcodes.html", rows=rows, sector=sector)


# ----- Checklist -----
@bp.route("/checklist", methods=["GET", "POST"])
def checklist():
    if request.method == "POST":
        _do(ops.save_checklist_item, "Item salvo.", request.form, request.form.get("id", type=int))
        return redirect(url_for("admin.checklist"))
    return render_template("admin/checklist.html", rows=queries.checklist(False),
                           edit=one("select * from checklist_items where id = %s", (request.args.get("edit", type=int),)))


# ----- Serviços -----
@bp.route("/servicos", methods=["GET", "POST"])
def services():
    if request.method == "POST":
        req = [r for r in request.form.getlist("required") if r in REQUIRED]
        sizes = [s for s in request.form.getlist("sizes")]
        _do(ops.save_service, "Serviço salvo.", request.form, req, sizes, request.form.get("id", type=int))
        return redirect(url_for("admin.services"))
    rows = query("select s.*, m.name module from services s join modules m on m.id = s.module_id order by m.id, s.name")
    return render_template("admin/services.html", rows=rows, modules=queries.modules(), required=REQUIRED,
                           edit=one("select * from services where id = %s", (request.args.get("edit", type=int),)))


# ----- Pendências -----
@bp.route("/pendencias", methods=["GET", "POST"])
def pendencies():
    if request.method == "POST":
        if request.form.get("id"):
            _do(ops.update_pendency, "Pendência atualizada.", request.form.get("id", type=int), request.form.get("status"),
                request.form.get("resolution"))
        else:
            _do(ops.create_pendency, "Pendência registrada.", request.form.get("environment_id", type=int),
                request.form.get("category"), request.form.get("description"))
        return redirect(url_for("admin.pendencies", st=request.args.get("st", ""), cat=request.args.get("cat", "")))
    st, cat = request.args.get("st") or None, request.args.get("cat") or None
    return render_template("admin/pendencies.html", rows=queries.pendencies(st, cat), st=st, cat=cat)


# ----- Relatórios -----
@bp.route("/relatorios")
def reports_page():
    users = query("select id, full_name, matricula from users order by full_name")
    fmt = request.args.get("fmt")
    if not fmt:
        today = datetime.date.today()
        return render_template("admin/reports.html", users=users, sectors=queries.sectors(),
                               start=today.replace(day=1).isoformat(), end=today.isoformat())
    try:
        start = datetime.date.fromisoformat(request.args["start"])
        end = datetime.date.fromisoformat(request.args["end"])
    except (KeyError, ValueError):
        flash("Período inválido.", "error")
        return redirect(url_for("admin.reports_page"))
    sector, uid = request.args.get("sector") or None, request.args.get("user", type=int)
    reqs, insps = queries.report_rows(start, end, sector, uid)
    who = next((u["full_name"] for u in users if u["id"] == uid), "Todos")
    title = "HRG · Relatório Operacional"
    sub = f"Período {start:%d/%m/%Y} a {end:%d/%m/%Y} · Setor: {sector or 'Todos'} · Responsável: {who}"
    name = f"relatorio_{start}_{end}"
    if fmt == "docx":
        return Response(reports.docx(title, sub, reqs, insps), headers={"Content-Disposition": f"attachment; filename={name}.docx"},
                        mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    return Response(reports.pdf(title, sub, reqs, insps), mimetype="application/pdf",
                    headers={"Content-Disposition": f"attachment; filename={name}.pdf"})
