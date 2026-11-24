"""PDF and Excel exports for the Chamados services report."""
from datetime import datetime
from io import BytesIO
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate
from xlsxwriter import Workbook


TITLE = "Relatório de serviços prestados"
TICKET_FIELDS = (
    ("protocol", "Protocolo"), ("title", "Título"), ("status", "Status"),
    ("category", "Categoria"), ("subcategory", "Subcategoria"),
    ("priority", "Prioridade"), ("requesterName", "Solicitante"),
    ("assigneeName", "Responsável"), ("deviceName", "Equipamento"),
    ("location", "Local"), ("createdAt", "Abertura"), ("closedAt", "Encerramento"),
    ("minutesSpent", "Tempo total (min)"), ("description", "Descrição"),
    ("symptoms", "Sintomas"), ("rootCause", "Causa raiz"), ("resolution", "Solução"),
)
INTERVENTION_FIELDS = (
    ("createdAt", "Data"), ("authorName", "Autor"), ("type", "Tipo"),
    ("minutesSpent", "Tempo (min)"), ("previousStatus", "Status anterior"),
    ("newStatus", "Novo status"), ("description", "Registro"),
    ("resolution", "Solução aplicada"),
)
TIME_ZONE = ZoneInfo("America/Sao_Paulo")


def field_value(row, key):
    value = row.get(key, "")
    if key.endswith("At") and value:
        return datetime.fromisoformat(value).astimezone(TIME_ZONE).strftime("%d/%m/%Y %H:%M")
    if key in {"status", "category", "priority", "type", "previousStatus", "newStatus"}:
        return value.replace("_", " ").capitalize()
    return value


def build_report(file_format, tickets, interventions):
    output = BytesIO()
    if file_format == "pdf":
        styles = getSampleStyleSheet()
        story = [
            Paragraph(TITLE, styles["Title"]),
            Paragraph(f"Chamados: {len(tickets)} · Horário de São Paulo", styles["Normal"]),
        ]
        for ticket in tickets:
            heading = escape(f'{ticket["protocol"]} — {ticket["title"]}')
            story.append(Paragraph(heading, styles["Heading2"]))
            for key, label in TICKET_FIELDS[2:]:
                value = field_value(ticket, key)
                if value != "":
                    text = escape(str(value)).replace("\n", "<br/>")
                    story.append(Paragraph(f"<b>{label}</b> {text}", styles["BodyText"]))
            history = interventions.get(ticket["id"], [])
            story.append(Paragraph("Intervenções", styles["Heading3"]))
            if not history:
                story.append(Paragraph("Nenhuma intervenção registrada.", styles["BodyText"]))
            for intervention in history:
                for index, (key, label) in enumerate(INTERVENTION_FIELDS):
                    value = field_value(intervention, key)
                    if value != "":
                        text = escape(str(value)).replace("\n", "<br/>")
                        style = "Heading4" if index == 0 else "BodyText"
                        story.append(Paragraph(f"<b>{label}</b> {text}", styles[style]))
        SimpleDocTemplate(output, pagesize=A4, title=TITLE).build(story)
    else:
        with Workbook(output, {"strings_to_formulas": False, "strings_to_urls": False}) as workbook:
            workbook.set_properties({"title": TITLE, "comments": "Datas no horário de São Paulo."})
            header = workbook.add_format({"bold": True, "bg_color": "#DCE8F2"})
            sheets = (
                ("Chamados", TICKET_FIELDS,
                 (tuple(field_value(ticket, key) for key, _ in TICKET_FIELDS) for ticket in tickets)),
                ("Intervenções", (("protocol", "Protocolo"),) + INTERVENTION_FIELDS,
                 ((ticket["protocol"], *(field_value(row, key) for key, _ in INTERVENTION_FIELDS))
                  for ticket in tickets for row in interventions.get(ticket["id"], []))),
            )
            for name, fields, rows in sheets:
                sheet = workbook.add_worksheet(name)
                sheet.write_row(0, 0, [label for _, label in fields], header)
                for column, (key, _) in enumerate(fields):
                    width = 45 if key in {"title", "description", "symptoms", "rootCause", "resolution"} else 22
                    sheet.set_column(column, column, width)
                last_row = 0
                for last_row, row in enumerate(rows, 1):
                    sheet.write_row(last_row, 0, row)
                sheet.autofilter(0, 0, last_row, len(fields) - 1)
                sheet.freeze_panes(1, 1)
    output.seek(0)
    return output
