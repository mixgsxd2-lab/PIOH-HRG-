from flask import Blueprint, render_template, request, redirect, url_for, flash, g, abort, jsonify
from auth import login_required
from services import ops, queries

bp = Blueprint("operator", __name__, url_prefix="/operator")
INSPECT_MODULES = ("hotelaria", "higienizacao")


@bp.before_request
@login_required()
def guard():
    pass


def can_inspect():
    if g.user["role"] == "admin":
        return True
    slugs = {m["id"]: m["slug"] for m in queries.modules()}
    return any(slugs.get(m) in INSPECT_MODULES for m in g.user["modules"])


@bp.route("/")
def index():
    rows = queries.operator_queue(g.user["id"], g.user["scope"])
    return render_template("operator/index.html", rows=rows, can_inspect=can_inspect())


@bp.route("/fila.json")
def queue_json():
    rows = queries.operator_queue(g.user["id"], g.user["scope"])
    return jsonify([{"id": r["id"], "status": r["status"]} for r in rows])


@bp.post("/solicitacoes/<int:rid>/aceitar")
def accept(rid):
    try:
        ops.accept_request(g.user["id"], rid, request.form.get("justification"))
        return redirect(url_for("operator.execute", rid=rid))
    except ops.OpsError as e:
        flash(str(e), "error")
        return redirect(url_for("operator.index"))


@bp.route("/solicitacoes/<int:rid>", methods=["GET", "POST"])
def execute(rid):
    r = queries.request(rid)
    if not r or (r["assigned_to"] != g.user["id"] and g.user["role"] != "admin"):
        abort(404)
    if request.method == "POST":
        items = []
        names, sizes = request.form.getlist("item"), request.form.getlist("size")
        qreq, qdel, just = request.form.getlist("qty_requested"), request.form.getlist("qty_delivered"), request.form.getlist("zero_just")
        for i, name in enumerate(names):
            items.append({"item": name, "size": sizes[i] if i < len(sizes) else "",
                          "qty_requested": qreq[i] if i < len(qreq) else "", "qty_delivered": qdel[i] if i < len(qdel) else "",
                          "zero_justification": just[i] if i < len(just) else ""})
        try:
            w, t = request.form.get("weight") or None, request.form.get("temperature") or None
            ops.finish_execution(g.user["id"], rid, request.form.get("notes"), w and float(w.replace(",", ".")),
                                 t and float(t.replace(",", ".")), items)
            flash("Execução finalizada. Aguardando confirmação da central.", "ok")
            return redirect(url_for("operator.index"))
        except ValueError:
            flash("Peso/temperatura inválidos.", "error")
        except ops.OpsError as e:
            flash(str(e), "error")
    return render_template("operator/execute.html", r=r, items=queries.request_items(rid), photos=queries.request_photos(rid),
                           form=request.form if request.method == "POST" else None)


@bp.route("/inspecao")
def inspect_pick():
    if not can_inspect():
        abort(403)
    return render_template("operator/inspect_pick.html")


@bp.route("/inspecao/<int:eid>")
def inspect(eid):
    if not can_inspect():
        abort(403)
    env = queries.environment(eid)
    if not env or not env["active"]:
        abort(404)
    items = queries.checklist()
    cats = {}
    for it in items:
        cats.setdefault(it["category"], []).append(it)
    return render_template("operator/inspect.html", env=env, cats=cats, request_id=request.args.get("req", type=int))


@bp.post("/inspecao/<int:eid>")
def inspect_submit(eid):
    if not can_inspect():
        abort(403)
    d = request.get_json(silent=True) or {}
    try:
        iid = ops.submit_inspection(g.user["id"], eid, d.get("request_id"), d.get("answers") or [], d.get("result"),
                                    d.get("block_reason"), d.get("notes"), d.get("pendencies") or [])
        return jsonify(ok=True, id=iid)
    except ops.OpsError as e:
        return jsonify(error=str(e)), 422


@bp.route("/historico")
def history():
    reqs, insps = queries.user_history(g.user["id"])
    return render_template("operator/history.html", reqs=reqs, insps=insps)
