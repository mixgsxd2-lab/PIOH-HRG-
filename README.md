# PIOH-HRG · Plataforma Integrada de Operações Hospitalares

Hospital Rio Grande. Flask + Jinja2 + PostgreSQL/Storage/Realtime (Supabase Free), deploy em 1 instância Render Free.

**Módulos:** Hotelaria, Higienização, Lavanderia, Manutenção, Transporte, Nutrição, Segurança Patrimonial.
**Rotas:** `/admin` (cadastros, pendências, relatórios PDF/Word) · `/operator` (fila, execução, inspeção com QR) · `/command` (Command Center, leitos) · `/dashboard`.

## Arquitetura
- Toda mutação passa por `services/ops.py`, em transação, chamando RPCs do schema `app` (`migrations/002_functions.sql`). Regras críticas (fluxo de status, SLA, justificativas ≥ 10 caracteres, leito bloqueado, foto em NC, aceite tardio) são garantidas no banco por funções, triggers e constraints.
- RLS em todas as tabelas; `anon`/`authenticated` não acessam nada, exceto `SELECT` em `rt_events` (eventos sem dados pessoais) para o Realtime. O frontend nunca escreve no banco.
- SLA calculado por timestamps (sem jobs). Reconexão automática do pool após suspensão do Render.
- Imagens comprimidas (cliente + servidor, JPEG ≤ 1280 px) e gravadas em bucket privado; acesso por URL assinada.
- Auditoria automática (`audit_log`) por trigger; senhas com scrypt; CSRF em todos os POSTs; bloqueio após 5 tentativas.

## Deploy
1. Crie o projeto no Supabase. Copie a connection string **Session pooler** (IPv4).
2. No Render: **New › Blueprint** apontando para este repositório (`render.yaml`, plano free). Preencha `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`, `SUPABASE_ANON_KEY` e `ADMIN_INITIAL_PASSWORD`.
3. O start executa `migrate.py` (cria tabelas, funções, RLS, bucket `pioh`, catálogo da lavanderia, checklist e equipe inicial) e sobe o Gunicorn.
4. Entre com a matrícula **7311** e a credencial inicial; troque-a em *Alterar credencial* e remova `ADMIN_INITIAL_PASSWORD`. Defina credenciais e módulos dos demais colaboradores em `/admin/colaboradores`.

## Local
```bash
pip install -r requirements.txt
cp .env.example .env   # ajuste DATABASE_URL etc.
python migrate.py
flask --app app set-password 7311
flask --app app run
```
Testes de fluxo (recriam o banco indicado): `TEST_DATABASE_URL=postgresql://.../pioh_test pytest -q`
