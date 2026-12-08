"""PIOH-HRG · Plataforma Integrada de Operações Hospitalares — Hospital Rio Grande."""
import os, datetime
from zoneinfo import ZoneInfo
from dotenv import load_dotenv

load_dotenv()

from flask import Flask, render_template, jsonify, request  # noqa: E402
from flask_wtf.csrf import CSRFProtect, CSRFError  # noqa: E402
import click  # noqa: E402
import auth  # noqa: E402
from db import one  # noqa: E402
from services import ops  # noqa: E402

TZ = ZoneInfo("America/Sao_Paulo")
csrf = CSRFProtect()

LABELS = {
    "status": {"pendente": "Pendente", "em_atendimento": "Em Atendimento", "aguardando_confirmacao": "Aguardando Confirmação",
               "encerrada": "Encerrada", "cancelada": "Cancelada", "bloqueada": "Bloqueada"},
    "priority": {"normal": "Normal", "urgente": "Urgente", "imediato": "Imediato", "critico": "Crítico"},
    "bed": {"liberado": "Liberado", "ocupado": "Ocupado", "higienizacao": "Higienização", "bloqueado": "Bloqueado",
            "aguardando_checagem": "Aguardando Checagem"},
    "bed_icon": {"liberado": "bi-check-circle", "ocupado": "bi-person-fill", "higienizacao": "bi-droplet-half",
                 "bloqueado": "bi-slash-circle", "aguardando_checagem": "bi-hourglass-split"},
    "bond": {"clt": "CLT", "cooperado": "Cooperado", "terceirizado": "Terceirizado", "pj": "PJ", "estagiario": "Estagiário"},
    "role": {"admin": "Administrador", "central": "Central", "gestor": "Gestor", "operador": "Operador"},
    "category": {"mobiliario": "Mobiliário", "banheiro": "Banheiro", "piso_paredes": "Piso/Paredes",
                 "gases_medicinais": "Gases Medicinais", "iluminacao": "Iluminação", "climatizacao": "Climatização"},
    "pend": {"manutencao": "Manutenção", "pintura": "Pintura", "hidraulica": "Hidráulica", "ti": "TI", "eletrica": "Elétrica"},
    "result": {"liberado": "Liberado", "bloqueado": "Bloqueado", "refazer": "Refazer Higienização"},
    "required": {"items": "Itens e quantidades", "photo_before": "Foto antes", "photo_after": "Foto depois",
                 "weight": "Peso (kg)", "temperature": "Temperatura (°C)"},
}
SIZES = ["P", "M", "G", "GG", "XG", "Infantil"]


def create_app():
    app = Flask(__name__)
    prod = os.getenv("FLASK_ENV", "production") == "production"
    app.config.update(
        SECRET_KEY=os.environ["SECRET_KEY"],
        SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_SECURE=prod,
        PERMANENT_SESSION_LIFETIME=datetime.timedelta(hours=12),
        MAX_CONTENT_LENGTH=9 * 1024 * 1024, WTF_CSRF_TIME_LIMIT=None,
        SEND_FILE_MAX_AGE_DEFAULT=86400 * 7, TEMPLATES_AUTO_RELOAD=not prod,
        # Acesso rápido de teste: local (DEV_QUICK_LOGIN=1 fora de produção, só localhost)
        # ou público temporário (QUICK_LOGIN_PUBLIC=1, qualquer endereço — desligar após os testes)
        DEV_QUICK_LOGIN=not prod and os.getenv("DEV_QUICK_LOGIN") == "1",
        QUICK_LOGIN_PUBLIC=os.getenv("QUICK_LOGIN_PUBLIC") == "1",
    )
    csrf.init_app(app)

    from routes import admin, operator, command, dashboard, api
    for bp in (auth.bp, admin.bp, operator.bp, command.bp, dashboard.bp, api.bp):
        app.register_blueprint(bp)

    app.before_request(auth.load_user)

    @app.after_request
    def headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        resp.headers.setdefault("Permissions-Policy", "camera=(self), microphone=()")
        if request.endpoint != "static" and "Cache-Control" not in resp.headers:
            resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.template_filter("dt")
    def fmt_dt(v, f="%d/%m/%Y %H:%M"):
        return v.astimezone(TZ).strftime(f) if v else "—"

    @app.template_filter("mins")
    def fmt_mins(a, b=None):
        if not a:
            return "—"
        delta = ((b or datetime.datetime.now(datetime.timezone.utc)) - a).total_seconds() / 60
        return f"{delta:.0f} min" if delta < 120 else f"{delta / 60:.1f} h"

    @app.template_filter("cpf")
    def fmt_cpf(v):
        return f"***.{v[3:6]}.{v[6:9]}-**" if v else "—"

    @app.context_processor
    def ctx():
        return dict(L=LABELS, SIZES=SIZES, now=datetime.datetime.now(datetime.timezone.utc), TEST_MODE=app.config["QUICK_LOGIN_PUBLIC"],
                    SUPABASE_URL=os.getenv("SUPABASE_URL", ""), SUPABASE_ANON_KEY=os.getenv("SUPABASE_ANON_KEY", ""))

    def err_page(code, msg):
        if request.path.startswith("/api/") or request.is_json:
            return jsonify(error=msg), code
        return render_template("error.html", code=code, msg=msg), code

    app.register_error_handler(CSRFError, lambda e: err_page(400, "Sessão expirada. Recarregue a página."))
    app.register_error_handler(401, lambda e: err_page(401, "Faça login novamente."))
    app.register_error_handler(403, lambda e: err_page(403, "Acesso não permitido para o seu perfil."))
    app.register_error_handler(404, lambda e: err_page(404, "Página não encontrada."))
    app.register_error_handler(413, lambda e: err_page(413, "Arquivo muito grande."))
    app.register_error_handler(ops.OpsError, lambda e: err_page(422, str(e)))

    @app.cli.command("set-password")
    @click.argument("matricula")
    @click.password_option()
    def set_password(matricula, password):
        u = one("select id from users where matricula = %s", (matricula,))
        if not u:
            raise click.ClickException("Matrícula não encontrada.")
        ops.set_password(None, u["id"], password)
        click.echo("Credencial definida.")

    _bootstrap_admin()
    return app


def _bootstrap_admin():
    """Se ADMIN_INITIAL_PASSWORD estiver definido e o admin ainda não tiver credencial, define-a (uma única vez)."""
    pwd = os.getenv("ADMIN_INITIAL_PASSWORD")
    if not pwd:
        return
    try:
        u = one("select id from users where role = 'admin' and password_hash is null order by id limit 1")
        if u:
            ops.set_password(None, u["id"], pwd)
    except Exception as e:  # banco indisponível no boot não deve derrubar o processo
        print("bootstrap admin:", e)


app = create_app()
