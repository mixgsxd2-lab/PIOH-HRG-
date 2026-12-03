from flask import Blueprint, request, jsonify, g, redirect, abort
from auth import login_required
from db import one
from services import ops, queries, storage

bp = Blueprint("api", __name__, url_prefix="/api")


@bp.route("/health")
def health():
    try:
        one("select 1")
        return jsonify(ok=True)
    except Exception:
        return jsonify(ok=False), 503


@bp.route("/ambientes")
@login_required()
def env_search():
    return jsonify(queries.env_search(request.args.get("q", ""), 20, request.args.get("beds") == "1"))


@bp.route("/ambientes/qr/<token>")
@login_required()
def env_qr(token):
    e = queries.env_by_token(token.strip())
    if not e:
        return jsonify(error="QR Code não reconhecido."), 404
    return jsonify({k: e[k] for k in ("id", "code", "sector", "bed_status")})


@bp.route("/eventos")
@login_required()
def events():
    """Fallback do Realtime: devolve o último id de evento para o cliente decidir se recarrega."""
    r = one("select coalesce(max(id), 0) id from rt_events")
    return jsonify(last=r["id"])


@bp.post("/upload")
@login_required()
def upload():
    f = request.files.get("file")
    if not f:
        return jsonify(error="Arquivo ausente."), 400
    try:
        path = storage.upload_image(f.read(), f"insp/{g.user['id']}")
        return jsonify(path=path)
    except storage.StorageError as e:
        return jsonify(error=str(e)), 422


@bp.post("/solicitacoes/<int:rid>/foto")
@login_required()
def request_photo(rid):
    kind = request.form.get("kind")
    f = request.files.get("file")
    if kind not in ("antes", "depois", "geral") or not f:
        return jsonify(error="Dados inválidos."), 400
    r = queries.request(rid)
    if not r or r["assigned_to"] != g.user["id"] or r["status"] != "em_atendimento":
        return jsonify(error="Fotos só podem ser anexadas pelo responsável durante o atendimento."), 403
    try:
        path = storage.upload_image(f.read(), f"req/{rid}")
        pid = ops.add_request_photo(g.user["id"], rid, kind, path)
        return jsonify(id=pid, path=path)
    except (storage.StorageError, ops.OpsError) as e:
        return jsonify(error=str(e)), 422


@bp.route("/media/<path:path>")
@login_required()
def media(path):
    if ".." in path or not one("select 1 from photos where path = %s", (path,)):
        abort(404)
    try:
        return redirect(storage.signed_url(path, 900))
    except storage.StorageError:
        abort(404)
