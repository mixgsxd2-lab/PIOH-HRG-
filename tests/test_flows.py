"""Fluxos críticos contra um PostgreSQL real. Uso: TEST_DATABASE_URL=postgresql://... pytest -q
O banco indicado é recriado do zero (use um banco descartável)."""
import os, sys, pathlib, itertools
import pytest
import psycopg2

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL não definido")
PWD = "Teste-" + os.urandom(6).hex()
_n = itertools.count(1)


@pytest.fixture(scope="module")
def ctx():
    base, name = URL.rsplit("/", 1)
    c = psycopg2.connect(base + "/postgres"); c.autocommit = True
    with c.cursor() as cur:
        cur.execute(f'drop database if exists "{name}" with (force)'); cur.execute(f'create database "{name}"')
    c.close()
    os.environ.update(DATABASE_URL=URL, SECRET_KEY="t" * 32, FLASK_ENV="development")
    os.environ.pop("ADMIN_INITIAL_PASSWORD", None)
    import migrate; migrate.main()
    import app as appmod
    from services import ops, storage
    storage.upload_image = lambda raw, folder: f"{folder}/fake{next(_n)}.jpg"
    a = appmod.app; a.config.update(WTF_CSRF_ENABLED=False, TESTING=True)
    from db import one, query
    ids = {r["matricula"]: r["id"] for r in query("select id, matricula from users")}
    mods = {r["slug"]: r["id"] for r in query("select id, slug from modules")}
    for m in ids:
        ops.set_password(None, ids[m], PWD)
    admin = ids["7311"]
    ops.save_user(admin, {"matricula": "7221", "full_name": "Elton Victor da Costa", "role": "operador"}, [mods["higienizacao"], mods["lavanderia"]], ids["7221"])
    ops.save_user(admin, {"matricula": "7364", "full_name": "Hudson Santos da Silva", "role": "central"}, list(mods.values()), ids["7364"])
    ops.save_user(admin, {"matricula": "7215", "full_name": "José Mário da Silva", "role": "operador"}, [mods["manutencao"]], ids["7215"])
    assert ops.bulk_environments(admin, "2º", "UTI", "201-203", "A,B") == 6
    envs = {r["code"]: r["id"] for r in query("select id, code from environments")}
    ops.save_service(admin, {"module_id": mods["higienizacao"], "name": "Higienização terminal", "default_priority": "urgente"}, [], [])
    svcs = {r["name"]: r["id"] for r in query("select id, name from services")}
    return dict(app=a, ids=ids, mods=mods, envs=envs, svcs=svcs, one=one, query=query, ops=ops)


def login(ctx, mat):
    c = ctx["app"].test_client()
    r = c.post("/login", data={"matricula": mat, "password": PWD})
    assert r.status_code == 302, r.data
    return c


def create(c, env, svc, prio="normal", **kw):
    return c.post("/command/solicitacoes", json=dict(environment_id=env, service_id=svc, priority=prio, **kw))


def test_auth_and_roles(ctx):
    c = ctx["app"].test_client()
    assert c.post("/login", data={"matricula": "7221", "password": "errada"}).status_code == 200
    assert c.get("/admin/").status_code == 302
    op = login(ctx, "7221")
    assert op.get("/admin/").status_code == 403
    assert op.get("/command/").status_code == 403
    assert op.get("/operator/").status_code == 200
    adm = login(ctx, "7311")
    for url in ("/admin/", "/admin/colaboradores", "/admin/ambientes", "/admin/servicos", "/admin/checklist", "/admin/empresas",
                "/admin/pendencias", "/admin/relatorios", "/admin/ambientes/qrcodes", "/command/", "/command/leitos", "/dashboard/",
                "/dashboard/ambientes?q=UTI", "/operator/inspecao", "/operator/historico"):
        assert adm.get(url).status_code == 200, url


def test_hygiene_flow_and_bed_status(ctx):
    one, envs = ctx["one"], ctx["envs"]
    central, op = login(ctx, "7364"), login(ctx, "7221")
    env = envs["2º-UTI-201-A"]
    r = create(central, env, ctx["svcs"]["Higienização terminal"], "critico")
    rid = r.get_json()["id"]
    assert one("select bed_status from environments where id=%s", (env,))["bed_status"] == "higienizacao"
    assert one("select sla_minutes from requests where id=%s", (rid,))["sla_minutes"] == 5
    # operador de outro módulo não aceita
    assert login(ctx, "7215").post(f"/operator/solicitacoes/{rid}/aceitar").status_code == 302
    assert one("select status from requests where id=%s", (rid,))["status"] == "pendente"
    op.post(f"/operator/solicitacoes/{rid}/aceitar")
    assert one("select status from requests where id=%s", (rid,))["status"] == "em_atendimento"
    op.post(f"/operator/solicitacoes/{rid}", data={"notes": "ok"})
    assert one("select status from requests where id=%s", (rid,))["status"] == "aguardando_confirmacao"
    assert one("select bed_status from environments where id=%s", (env,))["bed_status"] == "aguardando_checagem"
    # operador não pode encerrar; central confirma
    assert op.post(f"/command/solicitacoes/{rid}/confirmar", json={}).status_code == 403
    assert central.post(f"/command/solicitacoes/{rid}/confirmar", json={}).status_code == 200
    assert one("select status from requests where id=%s", (rid,))["status"] == "encerrada"
    # finalizada não volta
    with pytest.raises(Exception):
        ctx["query"]("update requests set status='em_atendimento' where id=%s", (rid,))
    assert central.post(f"/command/solicitacoes/{rid}/cancelar", json={"reason": "motivo qualquer longo"}).status_code == 422


def test_late_accept_requires_justification(ctx):
    central, op = login(ctx, "7364"), login(ctx, "7221")
    rid = create(central, ctx["envs"]["2º-UTI-202-A"], ctx["svcs"]["Higienização terminal"]).get_json()["id"]
    ctx["query"]("alter table requests disable trigger requests_guard")
    ctx["query"]("update requests set created_at = now() - interval '11 minutes' where id=%s", (rid,))
    ctx["query"]("alter table requests enable trigger requests_guard")
    op.post(f"/operator/solicitacoes/{rid}/aceitar", data={"justification": "curta"})
    assert ctx["one"]("select status from requests where id=%s", (rid,))["status"] == "pendente"
    op.post(f"/operator/solicitacoes/{rid}/aceitar", data={"justification": "Estava em outro atendimento crítico"})
    r = ctx["one"]("select status, accept_justification from requests where id=%s", (rid,))
    assert r["status"] == "em_atendimento" and r["accept_justification"]


def test_cancel_and_block_need_reason(ctx):
    central = login(ctx, "7364")
    rid = create(central, ctx["envs"]["2º-UTI-203-A"], ctx["svcs"]["Higienização terminal"]).get_json()["id"]
    assert central.post(f"/command/solicitacoes/{rid}/cancelar", json={"reason": "curto"}).status_code == 422
    assert central.post(f"/command/solicitacoes/{rid}/bloquear", json={"reason": "Ambiente interditado pela CCIH"}).status_code == 200
    assert ctx["one"]("select status from requests where id=%s", (rid,))["status"] == "bloqueada"


def test_inspection_rules(ctx):
    op, central = login(ctx, "7221"), login(ctx, "7364")
    env = ctx["envs"]["2º-UTI-201-B"]
    items = [r["id"] for r in ctx["query"]("select id from checklist_items where active order by id")]
    ans = [{"item_id": i, "answer": "C"} for i in items]
    ans[0] = {"item_id": items[0], "answer": "NC", "photos": []}
    ans[1] = {"item_id": items[1], "answer": "NA"}
    url = f"/operator/inspecao/{env}"
    assert "foto" in op.post(url, json={"answers": ans, "result": "liberado"}).get_json()["error"].lower()
    ans[0]["photos"] = ["insp/1/x.jpg"]
    assert op.post(url, json={"answers": ans, "result": "bloqueado", "block_reason": "curto"}).status_code == 422
    r = op.post(url, json={"answers": ans, "result": "bloqueado", "block_reason": "Vazamento no banheiro do leito",
                           "pendencies": [{"category": "hidraulica", "description": "Vazamento na pia"}]})
    assert r.status_code == 200, r.data
    i = ctx["one"]("select * from inspections where id=%s", (r.get_json()["id"],))
    expected = round(100 * (len(items) - 2) / (len(items) - 1), 2)
    assert float(i["conformity_pct"]) == expected  # N/A desconsiderado
    assert ctx["one"]("select bed_status from environments where id=%s", (env,))["bed_status"] == "bloqueado"
    assert ctx["one"]("select count(*) n from pendencies where environment_id=%s", (env,))["n"] == 1
    # leito bloqueado não recebe solicitação
    assert create(central, env, ctx["svcs"]["Higienização terminal"]).status_code == 422
    # desbloqueio exige justificativa
    central.post("/command/leitos", data={"environment_id": env, "status": "aguardando_checagem", "reason": "x"})
    assert ctx["one"]("select bed_status from environments where id=%s", (env,))["bed_status"] == "bloqueado"
    central.post("/command/leitos", data={"environment_id": env, "status": "aguardando_checagem", "reason": "Vazamento corrigido pela manutenção"})
    assert ctx["one"]("select bed_status from environments where id=%s", (env,))["bed_status"] == "aguardando_checagem"
    assert create(central, env, ctx["svcs"]["Higienização terminal"]).status_code == 200


def test_laundry_flow(ctx):
    central, op = login(ctx, "7364"), login(ctx, "7221")
    rid = create(central, ctx["envs"]["2º-UTI-202-B"], ctx["svcs"]["Bata"], "urgente",
                 items=[{"item": "Bata", "size": "G", "qty_requested": "5"}]).get_json()["id"]
    op.post(f"/operator/solicitacoes/{rid}/aceitar")
    form = {"item": ["Bata"], "size": ["G"], "qty_requested": ["5"], "qty_delivered": ["0"], "zero_just": [""]}
    op.post(f"/operator/solicitacoes/{rid}", data=form)
    assert ctx["one"]("select status from requests where id=%s", (rid,))["status"] == "em_atendimento"  # sem fotos
    from io import BytesIO
    for k in ("antes", "depois"):
        r = op.post(f"/api/solicitacoes/{rid}/foto", data={"kind": k, "file": (BytesIO(b"x"), "a.jpg")})
        assert r.status_code == 200, r.data
    op.post(f"/operator/solicitacoes/{rid}", data=form)
    assert ctx["one"]("select status from requests where id=%s", (rid,))["status"] == "em_atendimento"  # zero sem justificativa
    form["zero_just"] = ["Sem estoque de batas G na rouparia"]
    form["size"] = ["ZZ"]
    op.post(f"/operator/solicitacoes/{rid}", data=form)
    assert ctx["one"]("select status from requests where id=%s", (rid,))["status"] == "em_atendimento"  # tamanho inválido
    form["size"] = ["G"]; form["qty_delivered"] = ["4"]; form["weight"] = "2,5"
    op.post(f"/operator/solicitacoes/{rid}", data=form)
    r = ctx["one"]("select status, weight_kg from requests where id=%s", (rid,))
    assert r["status"] == "aguardando_confirmacao" and float(r["weight_kg"]) == 2.5
    assert central.get(f"/command/solicitacoes/{rid}").status_code == 200
    central.post(f"/command/solicitacoes/{rid}/confirmar")
    assert ctx["one"]("select status from requests where id=%s", (rid,))["status"] == "encerrada"


def test_termination_revokes_access(ctx):
    adm, op = login(ctx, "7311"), login(ctx, "7215")
    uid = ctx["ids"]["7215"]
    adm.post(f"/admin/colaboradores/{uid}/desligar", data={"date": "2026-12-01", "reason": "curto"})
    assert ctx["one"]("select active from users where id=%s", (uid,))["active"]
    adm.post(f"/admin/colaboradores/{uid}/desligar", data={"date": "2026-12-01", "reason": "Término do contrato de trabalho"})
    assert not ctx["one"]("select active from users where id=%s", (uid,))["active"]
    assert op.get("/operator/").status_code == 302  # sessão revogada
    c = ctx["app"].test_client()
    assert c.post("/login", data={"matricula": "7215", "password": PWD}).status_code == 200
    adm.post(f"/admin/colaboradores/{uid}/reativar")
    login(ctx, "7215")


def test_reports_dashboard_and_history(ctx):
    adm = login(ctx, "7311")
    r = adm.get("/admin/relatorios?fmt=pdf&start=2026-01-01&end=2027-01-01")
    assert r.status_code == 200 and r.data[:4] == b"%PDF"
    r = adm.get("/admin/relatorios?fmt=docx&start=2026-01-01&end=2027-01-01")
    assert r.status_code == 200 and r.data[:2] == b"PK"
    for d in (1, 30):
        assert adm.get(f"/dashboard/?days={d}").status_code == 200
    assert adm.get(f"/dashboard/ambiente/{ctx['envs']['2º-UTI-201-B']}").status_code == 200
    assert adm.get("/command/board.json").status_code == 200


def test_security_baseline(ctx):
    rows = ctx["query"]("select tablename from pg_tables where schemaname='public' and not rowsecurity")
    assert rows == [], rows
    assert ctx["one"]("select count(*) n from audit_log where entity='requests'")["n"] > 0
    assert ctx["one"]("select count(*) n from audit_log where data::text like '%%scrypt%%'")["n"] == 0
    ctx["app"].config["WTF_CSRF_ENABLED"] = True
    try:
        c = ctx["app"].test_client()
        assert c.post("/login", data={"matricula": "7311", "password": PWD}).status_code == 400
    finally:
        ctx["app"].config["WTF_CSRF_ENABLED"] = False


def test_cpf_validation(ctx):
    from services.ops import valid_cpf
    assert valid_cpf("52998224725") and not valid_cpf("12345678900") and not valid_cpf("11111111111")


def test_quick_login_only_when_enabled(ctx):
    a = ctx["app"]
    c = a.test_client()
    old = a.config.get("DEV_QUICK_LOGIN")
    try:
        a.config["DEV_QUICK_LOGIN"] = False
        assert c.post("/login/teste/7311").status_code == 404
        assert b"Acesso r\xc3\xa1pido" not in c.get("/login").data
        a.config["DEV_QUICK_LOGIN"] = True
        assert c.post("/login/teste/7311", environ_base={"REMOTE_ADDR": "10.0.0.5"}).status_code == 404
        assert b"Acesso r\xc3\xa1pido" in c.get("/login").data
        r = c.post("/login/teste/7364")
        assert r.status_code == 302 and r.headers["Location"].endswith("/command/")
        assert c.get("/command/").status_code == 200
    finally:
        a.config["DEV_QUICK_LOGIN"] = old
