"""PDF e Excel do Relatório de Débitos de uma empresa. Somente leitura: recebem o que `asaas.debitos.relatorio` já calculou,
então a tela, o PDF e o Excel mostram sempre os mesmos números."""
import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from app.modules.exportacao.rotulos import FORMA_PT, brl, data_br
from app.modules.exportacao.pdf_resumo import _tabela
from app.modules.exportacao.xlsx import DOURADO, GRAFITE, MARFIM, _fmt_cnpj, _txt
from app.modules.relatorios import pdf as base
from app.modules.relatorios.pdf import DOURADO as PDF_DOURADO, esc, limpar

COR = {"paga": "#2f6b3f", "vencida": "#a33b2d", "em_aberto": "#84662f"}
COR_XLSX = {"paga": "DDEBDD", "vencida": "F3D9D4", "em_aberto": "F4EAD2"}
ROT_SIT = {None: "Todas", "paga": "Pago", "em_aberto": "Em aberto", "vencida": "Vencido"}
BORDA = Side(style="thin", color="DDD4C2")


def _periodo(f: dict) -> str:
    if f["de"] and f["ate"]:
        return f"{data_br(f['de'])} a {data_br(f['ate'])}"
    if f["de"]:
        return f"a partir de {data_br(f['de'])}"
    if f["ate"]:
        return f"até {data_br(f['ate'])}"
    return "Todo o período"


def _filtros_texto(rel: dict) -> list[tuple[str, str]]:
    f = rel["filtros"]
    return [("Situação", ROT_SIT[f["situacao"]]), ("Período (vencimento)", _periodo(f)),
            ("Ordem", "Vencimento, do mais antigo ao mais novo" if f["ordem"] == "asc" else "Vencimento, do mais novo ao mais antigo")]


def _linhas(rel: dict) -> list[list]:
    return [[i["descricao"] or "—", i["valor_centavos"], i["vencimento"], i["data_pagamento"], i["situacao"], i["forma"], i["numero_parcela"]] for i in rel["itens"]]


def gerar_pdf(*, empresa: dict, rel: dict, usuario: str, agora: str, sindicato: str | None = None) -> bytes:
    st = base._estilos()
    buf = io.BytesIO()

    def rodape(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7); canvas.setFillColor(colors.HexColor("#555555"))
        canvas.drawString(15 * mm, 9 * mm, limpar(f"Tavares de Melo Advogados Associados{base._sind(sindicato)} · Relatório de Débitos · emitido em {agora} por {usuario}"))
        canvas.drawRightString(A4[0] - 15 * mm, 9 * mm, f"Página {doc.page}")
        canvas.setStrokeColor(PDF_DOURADO); canvas.setLineWidth(1.2)
        canvas.line(15 * mm, A4[1] - 12 * mm, A4[0] - 15 * mm, A4[1] - 12 * mm)
        canvas.restoreState()

    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=17 * mm, bottomMargin=15 * mm,
                            title=limpar(f"Relatório de Débitos — {empresa['nome']}"), author="Tavares de Melo Advogados Associados", subject="Relatório de Débitos")
    larg = A4[0] - 30 * mm
    el: list = base._cabecalho("Relatório de Débitos", agora, usuario, st, sindicato)
    cnpj = _fmt_cnpj(empresa.get("cnpj"))
    el.append(Paragraph(f"<b>{esc(empresa['nome'])}</b>" + (f" — CNPJ {esc(cnpj)}" if cnpj else ""), st["h2"]))
    el.append(Paragraph(" · ".join(f"<b>{esc(k)}:</b> {esc(v)}" for k, v in _filtros_texto(rel)), st["s"]))
    el.append(Spacer(1, 4 * mm))
    r = rel["resumo"]
    el.append(_tabela([[Paragraph(t, st["cab"]) for t in ("Total de débitos", "Total pago", "Saldo pendente", "Vencidos")],
                       [Paragraph(f"<b>{esc(v)}</b>", st["n"]) for v in (brl(r["total_debitos_centavos"]), brl(r["total_pago_centavos"]),
                                                                              brl(r["saldo_pendente_centavos"]),
                                                                              f"{r['vencidos_qtd']} ({brl(r['vencidos_centavos'])})")]],
                      [larg / 4] * 4, st))
    el.append(Spacer(1, 4 * mm))
    if not rel["itens"]:
        el.append(Paragraph("Nenhum lançamento encontrado para os filtros escolhidos.", st["n"]))
    else:
        cab = [Paragraph(t, st["cab"]) for t in ("Descrição", "Valor", "Vencimento", "Pagamento", "Situação")]
        corpo = []
        for i in rel["itens"]:
            desc = i["descricao"] or "—"
            if i["numero_parcela"]:
                desc += f" (parcela {i['numero_parcela']})"
            corpo.append([Paragraph(esc(desc), st["s"]), Paragraph(esc(brl(i["valor_centavos"])), st["s"]), Paragraph(data_br(i["vencimento"]), st["s"]),
                          Paragraph(data_br(i["data_pagamento"]) if i["data_pagamento"] else "—", st["s"]),
                          Paragraph(f'<font color="{COR[i["situacao"]]}"><b>{esc(i["situacao_rotulo"])}</b></font>', st["s"])])
        el.append(_tabela([cab] + corpo, [larg * 0.40, larg * 0.16, larg * 0.14, larg * 0.14, larg * 0.16], st))
    if r["estornadas_ignoradas"]:
        el.append(Spacer(1, 3 * mm))
        el.append(Paragraph(f"Observação: {r['estornadas_ignoradas']} cobrança(s) estornada(s) não entram nos valores acima.", st["s"]))
    doc.build(el, onFirstPage=rodape, onLaterPages=rodape)
    return buf.getvalue()


def gerar_xlsx(*, empresa: dict, rel: dict, usuario: str, agora: str, sindicato: str | None = None) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Débitos"
    ws.sheet_properties.tabColor = DOURADO
    _txt(ws, 1, 1, "Tavares de Melo Advogados Associados").font = Font(bold=True, size=14, color=GRAFITE)
    _txt(ws, 2, 1, f"Relatório de Débitos — {empresa['nome']} — gerado em {agora} por {usuario}").font = Font(italic=True, color="555555")
    linha0 = 4
    cols = [("Descrição", 46), ("Valor (R$)", 16), ("Vencimento", 14), ("Data do pagamento", 18), ("Situação", 14), ("Forma", 12), ("Parcela", 9)]
    for n, (t, w) in enumerate(cols, 1):
        c = _txt(ws, linha0, n, t)
        c.font, c.fill, c.alignment = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor=GRAFITE), Alignment(horizontal="center", vertical="center")
        ws.column_dimensions[get_column_letter(n)].width = w
    from datetime import date
    for r, i in enumerate(rel["itens"], linha0 + 1):
        _txt(ws, r, 1, i["descricao"] or "—")
        c = ws.cell(row=r, column=2, value=i["valor_centavos"] / 100); c.number_format = '"R$" #,##0.00'
        for col, iso in ((3, i["vencimento"]), (4, i["data_pagamento"])):
            c = ws.cell(row=r, column=col, value=date.fromisoformat(iso[:10]) if iso else None); c.number_format = "DD/MM/YYYY"
        s = _txt(ws, r, 5, i["situacao_rotulo"]); s.fill = PatternFill("solid", fgColor=COR_XLSX[i["situacao"]]); s.font = Font(bold=True)
        _txt(ws, r, 6, FORMA_PT.get(i["forma"], i["forma"] or "—"))
        ws.cell(row=r, column=7, value=i["numero_parcela"])
        for col in range(1, 8):
            ws.cell(row=r, column=col).border = Border(bottom=BORDA)
            ws.cell(row=r, column=col).alignment = Alignment(vertical="top", wrap_text=(col == 1))
    fim = linha0 + len(rel["itens"])
    ws.freeze_panes = ws.cell(row=linha0 + 1, column=1)
    ws.auto_filter.ref = f"A{linha0}:G{max(fim, linha0 + 1)}"
    ws.page_setup.orientation, ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = "landscape", 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = f"{linha0}:{linha0}"

    r2 = wb.create_sheet("Resumo")
    r2.column_dimensions["A"].width, r2.column_dimensions["B"].width = 30, 48
    _txt(r2, 1, 1, "Resumo do Relatório de Débitos").font = Font(bold=True, size=13)
    res = rel["resumo"]
    dados: list[tuple[str, object]] = [("Empresa", empresa["nome"]), ("CNPJ", _fmt_cnpj(empresa.get("cnpj"))), ("Sindicato", sindicato or ""), ("Gerado em", agora),
                                       ("Gerado por", usuario), ("", ""), *_filtros_texto(rel), ("", ""),
                                       ("Total de débitos", res["total_debitos_centavos"] / 100), ("Total pago", res["total_pago_centavos"] / 100),
                                       ("Saldo pendente", res["saldo_pendente_centavos"] / 100), ("Vencidos (quantidade)", res["vencidos_qtd"]),
                                       ("Vencidos (valor)", res["vencidos_centavos"] / 100), ("Lançamentos listados", res["lancamentos"]),
                                       ("Estornadas (fora dos valores)", res["estornadas_ignoradas"])]
    for k, (nome, v) in enumerate(dados, 3):
        a = _txt(r2, k, 1, nome); a.font = Font(bold=True)
        if isinstance(v, float):
            b = r2.cell(row=k, column=2, value=v); b.number_format = '"R$" #,##0.00'; b.alignment = Alignment(horizontal="left")
        elif isinstance(v, int):
            b = r2.cell(row=k, column=2, value=v); b.alignment = Alignment(horizontal="left")
        else:
            _txt(r2, k, 2, v)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
