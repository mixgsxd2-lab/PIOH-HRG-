from flask import Blueprint, render_template, request, redirect, url_for, flash, g, abort, jsonify
from auth import login_required
from services import ops, queries

bp = Blueprint("command", __name__, url_prefix="/command")


@bp.before_request
@login_required("admin", "central")
def guard():
    pass


def _ser(r):
    keys = ("id", "status", "priority", "sla_minutes", "env_code", "sector", "service", "color", "icon", "module",
            "module_slug", "module_id", "assignee", "assigned_to", "notes", "created_ts", "deadline_ts", "sla_late",
            "accept_justification", "close_reason", "bed_status")
    d = {k: r[k] for k in keys}
    for k in ("accepted_at", "executed_at", "closed_at"):
        d[k] = int(r[k].timestamp()) if r[k] else None
    return d


@bp.route("/")
def index():
    return render_template("command/index.html", modules=queries.modules(), services=queries.active_services(g.user["scope"]),
                           people=queries.operators_by_module())


@bp.route("/board.json")
def board():
    rows = queries.command_board(g.user["scope"], request.args.get("module", type=int))
    return jsonify([_ser(r) for r in rows])


@bp.post("/solicitacoes")
def create():
    d = request.get_json(silent=True) or {}
    svc = next((s for s in queries.active_services(g.user["scope"]) if s["id"] == d.get("service_id")), None)
    if not svc:
        return jsonify(error="Serviço inválido para o seu escopo."), 422
    try:
        rid = ops.create_request(g.user["id"], d.get("environment_id"), svc["id"], d.get("priority") or svc["default_priority"],
                                 d.get("assigned_to") or None, d.get("notes"), d.get("items") or [])
        return jsonify(ok=True, id=rid)
    except ops.OpsError as e:
        return jsonify(error=str(e)), 422


def _scoped(rid):
    r = queries.request(rid)
    if not r or (g.user["scope"] is not None and r["module_id"] not in g.user["scope"]):
        abort(404)
    return r


@bp.post("/solicitacoes/<int:rid>/<action>")
def act(rid, action):
    _scoped(rid)
    d = request.get_json(silent=True) or request.form
    try:
        if action == "confirmar":
            ops.confirm_request(g.user["id"], rid)
        elif action in ("cancelar", "bloquear"):
            ops.close_request(g.user["id"], rid, "cancelada" if action == "cancelar" else "bloqueada", d.get("reason"))
        elif action == "atribuir":
            ops.assign_request(g.user["id"], rid, int(d["assigned_to"]) if d.get("assigned_to") else None)
        else:
            abort(404)
    except ops.OpsError as e:
        if request.is_json:
            return jsonify(error=str(e)), 422
        flash(str(e), "error")
        return redirect(url_for("command.detail", rid=rid))
    if request.is_json:
        return jsonify(ok=True)
    flash("Solicitação atualizada.", "ok")
    return redirect(url_for("command.detail", rid=rid))


@bp.route("/solicitacoes/<int:rid>")
def detail(rid):
    r = _scoped(rid)
    return render_template("command/detail.html", r=r, items=queries.request_items(rid), photos=queries.request_photos(rid))


@bp.route("/leitos.json")
def beds_json():
    rows = queries.beds(request.args.get("sector") or None)
    return jsonify([{"id": b["id"], "st": b["bed_status"], "since": int(b["status_changed_at"].timestamp()), "pend": b["pend"]}
                    for b in rows])


@bp.route("/leitos", methods=["GET", "POST"])
def beds():
    if request.method == "POST":
        try:
            ops.change_bed_status(g.user["id"], request.form.get("environment_id", type=int), request.form.get("status"),
                                  request.form.get("reason"))
            flash("Status do leito atualizado.", "ok")
        except ops.OpsError as e:
            flash(str(e), "error")
        return redirect(url_for("command.beds", sector=request.args.get("sector", "")))
    sector = request.args.get("sector") or None
    rows = queries.beds(sector)
    counts = {}
    for b in rows:
        counts[b["bed_status"]] = counts.get(b["bed_status"], 0) + 1
    return render_template("command/beds.html", rows=rows, sectors=queries.sectors(), sector=sector, counts=counts)
