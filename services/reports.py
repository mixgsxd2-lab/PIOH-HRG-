"""Relatórios PDF (fpdf2) e Word (python-docx) gerados em memória."""
import io
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Sao_Paulo")
STATUS = {"pendente": "Pendente", "em_atendimento": "Em Atendimento", "aguardando_confirmacao": "Aguard. Confirmação",
          "encerrada": "Encerrada", "cancelada": "Cancelada", "bloqueada": "Bloqueada"}
RESULT = {"liberado": "Liberado", "bloqueado": "Bloqueado", "refazer": "Refazer Higienização"}


def _dt(v):
    return v.astimezone(TZ).strftime("%d/%m/%Y %H:%M") if v else "-"


def _tables(reqs, insps):
    rq = [["#", "Abertura", "Módulo", "Serviço", "Ambiente", "Prior.", "Status", "Responsável", "SLA"]]
    for r in reqs:
        rq.append([str(r["id"]), _dt(r["created_at"]), r["module"], r["service"], r["env_code"], r["priority"],
                   STATUS[r["status"]], r["assignee"] or "-", "Vencido" if r["sla_late"] else "OK"])
    ins = [["#", "Data", "Ambiente", "Setor", "Inspetor", "Conformidade", "Resultado", "Motivo"]]
    for i in insps:
        ins.append([str(i["id"]), _dt(i["finished_at"]), i["env_code"], i["sector"], i["inspector"],
                    f"{i['conformity_pct']}%" if i["conformity_pct"] is not None else "-",
                    RESULT.get(i["result"], "-"), i["block_reason"] or ""])
    return rq, ins


def pdf(title, subtitle, reqs, insps):
    from fpdf import FPDF
    rq, ins = _tables(reqs, insps)
    doc = FPDF(orientation="L", format="A4")
    doc.set_auto_page_break(True, 12)
    doc.add_page()
    doc.set_font("helvetica", "B", 14)
    doc.cell(0, 8, _latin(title), new_x="LMARGIN", new_y="NEXT")
    doc.set_font("helvetica", "", 9)
    doc.cell(0, 6, _latin(subtitle), new_x="LMARGIN", new_y="NEXT")
    for name, rows, widths in (("Solicitações", rq, (14, 30, 30, 38, 40, 20, 34, 50, 18)),
                               ("Inspeções", ins, (14, 30, 40, 40, 50, 26, 36, 40))):
        doc.ln(3)
        doc.set_font("helvetica", "B", 11)
        doc.cell(0, 7, _latin(f"{name} ({len(rows) - 1})"), new_x="LMARGIN", new_y="NEXT")
        doc.set_font("helvetica", "", 7)
        with doc.table(col_widths=widths, text_align="LEFT", line_height=4.5) as t:
            for row in rows:
                t.row([_latin(c) for c in row])
    return bytes(doc.output())


def _latin(s):
    return str(s).encode("latin-1", "replace").decode("latin-1")


def docx(title, subtitle, reqs, insps):
    from docx import Document
    from docx.shared import Pt
    from docx.enum.section import WD_ORIENT
    rq, ins = _tables(reqs, insps)
    d = Document()
    sec = d.sections[0]
    sec.orientation, sec.page_width, sec.page_height = WD_ORIENT.LANDSCAPE, sec.page_height, sec.page_width
    d.add_heading(title, 1)
    d.add_paragraph(subtitle)
    for name, rows in (("Solicitações", rq), ("Inspeções", ins)):
        d.add_heading(f"{name} ({len(rows) - 1})", 2)
        t = d.add_table(rows=len(rows), cols=len(rows[0]))
        t.style = "Light Grid Accent 1"
        for i, row in enumerate(rows):
            for j, val in enumerate(row):
                cell = t.cell(i, j)
                cell.text = val
                for p in cell.paragraphs:
                    for run in p.runs:
                        run.font.size = Pt(8)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()
