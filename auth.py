"""Autenticação por matrícula + credencial e controle de acesso por perfil/módulo."""
from functools import wraps
from flask import Blueprint, render_template, request, redirect, url_for, session, flash, g, abort, current_app
from werkzeug.security import check_password_hash
from db import one, query
from services import ops

bp = Blueprint("auth", __name__)
HOME = {"admin": "admin.index", "central": "command.index", "gestor": "dashboard.index", "operador": "operator.index"}
DUMMY_HASH = "scrypt:32768:8:1$x$" + "0" * 128


def load_user():
    g.user = None
    uid = session.get("uid")
    if not uid:
        return
    u = one("""select u.id, u.matricula, coalesce(nullif(u.social_name,''), u.full_name) name, u.role, u.active,
        right(left(coalesce(u.password_hash,''), 40), 12) pv, coalesce(array_agg(m.module_id) filter (where m.module_id is not null), '{}') modules
        from users u left join user_modules m on m.user_id = u.id where u.id = %s group by u.id""", (uid,))
    if not u or not u["active"] or session.get("pv") != u["pv"]:
        session.clear()
        return
    u["scope"] = None if u["role"] == "admin" else list(u["modules"])
    g.user = u


def _pv(uid):
    r = one("select right(left(coalesce(password_hash,''), 40), 12) h from users where id = %s", (uid,))
    return r["h"] if r else None


def login_required(*roles):
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            if not g.get("user"):
                if request.path.startswith("/api/") or request.is_json:
                    abort(401)
                return redirect(url_for("auth.login", next=request.path))
            if roles and g.user["role"] not in roles:
                abort(403)
            return fn(*a, **kw)
        return wrapper
    return deco


@bp.route("/")
def root():
    if not g.get("user"):
        return redirect(url_for("auth.login"))
    return redirect(url_for(HOME[g.user["role"]]))


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        mat = (request.form.get("matricula") or "").strip()
        pwd = request.form.get("password") or ""
        u = one("""select id, password_hash, active, role, (locked_until > now()) locked from users where matricula = %s""",
                (mat,))
        ok = bool(u and u["password_hash"] and u["active"] and not u["locked"]
                  and check_password_hash(u["password_hash"], pwd))
        if not u:
            check_password_hash(DUMMY_HASH, pwd)  # tempo constante
        if u and not u["locked"] and u["active"]:
            ops.register_login(u["id"], ok)
        if ok:
            session.clear()
            session.permanent = True
            session["uid"] = u["id"]
            session["pv"] = u["password_hash"][:40][-12:]
            nxt = request.args.get("next", "")
            return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for(HOME[u["role"]]))
        flash("Acesso bloqueado temporariamente por tentativas inválidas." if u and u["locked"]
              else "Matrícula ou credencial inválida.", "error")
    return render_template("login.html", quick=_quick_users())


def _quick_enabled():
    cfg = current_app.config
    return cfg.get("QUICK_LOGIN_PUBLIC") or (cfg.get("DEV_QUICK_LOGIN") and request.remote_addr in ("127.0.0.1", "::1"))


def _quick_users():
    if not _quick_enabled():
        return []
    return query("""select matricula, coalesce(nullif(social_name,''), full_name) name, role from users
        where active order by array_position(array['admin','central','gestor','operador'], role), matricula""")


@bp.post("/login/teste/<mat>")
def quick_login(mat):
    if not _quick_enabled():
        abort(404)
    u = one("select id, role, password_hash from users where matricula = %s and active", (mat,))
    if not u:
        abort(404)
    session.clear()
    session["uid"] = u["id"]
    session["pv"] = (u["password_hash"] or "")[:40][-12:]
    return redirect(url_for(HOME[u["role"]]))


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("auth.login"))


@bp.route("/credencial", methods=["GET", "POST"])
@login_required()
def password():
    if request.method == "POST":
        u = one("select password_hash from users where id = %s", (g.user["id"],))
        if not check_password_hash(u["password_hash"] or DUMMY_HASH, request.form.get("current", "")):
            flash("Credencial atual incorreta.", "error")
        elif request.form.get("new") != request.form.get("confirm"):
            flash("A confirmação não confere.", "error")
        else:
            try:
                ops.set_password(g.user["id"], g.user["id"], request.form.get("new"))
                session["pv"] = _pv(g.user["id"])
                flash("Credencial alterada.", "ok")
                return redirect(url_for("auth.root"))
            except ops.OpsError as e:
                flash(str(e), "error")
    return render_template("password.html")
