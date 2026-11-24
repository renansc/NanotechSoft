"""PDF and Excel exports for the Chamados services report."""
from datetime import datetime
from io import BytesIO
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate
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
    ("id", "Item"), ("createdAt", "Data"), ("authorName", "Autor"), ("type", "Tipo"),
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


HISTORY_FIELDS = TICKET_FIELDS[:2] + INTERVENTION_FIELDS


def history_rows(tickets, interventions):
    for ticket in tickets:
        for item in interventions.get(ticket["id"], ()):
            yield (
                ticket["protocol"], ticket["title"],
                *(field_value(item, key) for key, _ in INTERVENTION_FIELDS),
            )


def build_report(file_format, tickets, interventions):
    output = BytesIO()
    total = sum(len(items) for items in interventions.values())
    if file_format == "pdf":
        styles = getSampleStyleSheet()
        cell_style = ParagraphStyle("HistoryCell", fontSize=8, leading=10)
        header_style = ParagraphStyle("HistoryHeader", parent=cell_style, fontName="Helvetica-Bold")

        def cell(value, style=cell_style):
            return Paragraph(escape(str(value)).replace("\n", "<br/>"), style)

        story = [
            Paragraph(TITLE, styles["Title"]),
            Paragraph(f"Chamados: {len(tickets)} · Itens do histórico: {total} · Horário de São Paulo",
                      styles["BodyText"]),
        ]
        if total:
            rows = [[cell(label, header_style) for _, label in HISTORY_FIELDS]]
            rows.extend([cell(value) for value in row] for row in history_rows(tickets, interventions))
            story.append(LongTable(
                rows, colWidths=[72, 86, 32, 58, 62, 63, 45, 58, 58, 121, 120],
                repeatRows=1, splitInRow=1,
                style=[
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DCE8F2")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LINEBELOW", (0, 0), (-1, -1), 0.4, colors.HexColor("#CAD4DE")),
                ],
            ))
        else:
            story.append(Paragraph("Nenhum item de histórico registrado.", styles["BodyText"]))
        SimpleDocTemplate(
            output, pagesize=landscape(A4), leftMargin=25, rightMargin=25,
            topMargin=30, bottomMargin=30, title=TITLE,
        ).build(story)
    else:
        with Workbook(output, {"strings_to_formulas": False, "strings_to_urls": False}) as workbook:
            workbook.set_properties({"title": TITLE, "comments": "Datas no horário de São Paulo."})
            header = workbook.add_format({"bold": True, "bg_color": "#DCE8F2"})
            sheets = (
                ("Histórico", HISTORY_FIELDS, history_rows(tickets, interventions)),
                ("Chamados", TICKET_FIELDS,
                 (tuple(field_value(ticket, key) for key, _ in TICKET_FIELDS) for ticket in tickets)),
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
                sheet.freeze_panes(1, 2)
    output.seek(0)
    return output
