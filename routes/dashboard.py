from flask import Blueprint, render_template, request, g, abort
from auth import login_required
from services import queries

bp = Blueprint("dashboard", __name__, url_prefix="/dashboard")


@bp.before_request
@login_required("admin", "central", "gestor")
def guard():
    pass


@bp.route("/")
def index():
    days = min(max(request.args.get("days", 30, type=int), 1), 365)
    module, sector = request.args.get("module", type=int), request.args.get("sector") or None
    data = queries.dashboard(days, g.user["scope"], module, sector)
    return render_template("dashboard/index.html", d=data, days=days, module=module, sector=sector,
                           modules=queries.modules(), sectors=queries.sectors())


@bp.route("/ambiente/<int:eid>")
def environment(eid):
    env = queries.environment(eid)
    if not env:
        abort(404)
    return render_template("dashboard/environment.html", env=env, h=queries.env_history(eid))


@bp.route("/ambientes")
def environments():
    q = request.args.get("q", "")
    return render_template("dashboard/environments.html", rows=queries.env_search(q, 100) if q else [], q=q)
