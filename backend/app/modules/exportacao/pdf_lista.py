"""PDF da lista de empresas (paisagem): identificação do sistema, título, data, critérios, totais e tabela."""
import io

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.modules.asaas.situacao import ROTULO as FIN_ROTULO
from app.modules.exportacao.rotulos import brl, data_br
from app.modules.relatorios import pdf as base
from app.modules.relatorios.pdf import DOURADO, PRINCIPAL, cep_fmt, cnpj_fmt, esc, fone_fmt, limpar

PAG = landscape(A4)
LARG = PAG[0] - 24 * mm
COR_FIN = {"em_debito": "#a33b2d", "a_vencer": "#84662f", "em_dia": "#2f6b3f", "sem_vinculo": "#77716a"}


def gerar(*, titulo: str, criterios: list[tuple[str, str]], empresas: list[dict], total: int, totais: dict, usuario: str, agora: str, sindicato: str | None = None) -> bytes:
    st = base._estilos()
    buf = io.BytesIO()

    def rodape(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(colors.HexColor("#555555"))
        canvas.drawString(12 * mm, 8 * mm, limpar(f"Tavares de Melo Advogados Associados{base._sind(sindicato)} · {titulo} · gerado em {agora} por {usuario}"))
        canvas.drawRightString(PAG[0] - 12 * mm, 8 * mm, f"Página {doc.page}")
        canvas.setStrokeColor(DOURADO); canvas.setLineWidth(1.2)
        canvas.line(12 * mm, PAG[1] - 10 * mm, PAG[0] - 12 * mm, PAG[1] - 10 * mm)
        canvas.restoreState()

    doc = SimpleDocTemplate(buf, pagesize=PAG, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=14 * mm, bottomMargin=13 * mm,
                            title=limpar(titulo), author="Tavares de Melo Advogados Associados", subject="Lista de empresas")
    antes = base.LARGURA
    base.LARGURA = LARG
    try:
        el: list = base._cabecalho(titulo, agora, usuario, st, sindicato)
    finally:
        base.LARGURA = antes
    crit = [[Paragraph("<b>Filtros aplicados</b>", st["n"]), ""]] + [[Paragraph(esc(k), st["s"]), Paragraph(esc(v), st["s"])] for k, v in criterios]
    if not criterios:
        crit.append([Paragraph("Nenhum filtro", st["s"]), Paragraph("Todas as empresas.", st["s"])])
    t = Table(crit, colWidths=[45 * mm, LARG - 45 * mm])
    t.setStyle(TableStyle([("SPAN", (0, 0), (1, 0)), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#efe8da")), ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#ddd4c2")),
                           ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
    el += [t, Spacer(1, 5)]
    aviso = f" (exibindo as primeiras {len(empresas)})" if total > len(empresas) else ""
    el.append(Paragraph(f"<b>{total}</b> empresa(s){aviso} · <font color='{COR_FIN['em_debito']}'><b>{totais['em_debito']}</b> em débito ({brl(totais['valor_vencido_centavos'])})</font> · "
                        f"<font color='{COR_FIN['a_vencer']}'><b>{totais['a_vencer']}</b> com boletos a vencer ({brl(totais['valor_a_vencer_centavos'])})</font> · "
                        f"<font color='{COR_FIN['em_dia']}'><b>{totais['em_dia']}</b> em dia</font> · <b>{totais['sem_vinculo']}</b> sem dados financeiros", st["n"]))
    el.append(Spacer(1, 5))
    cab = [Paragraph(x, st["cab"]) for x in ("Nº", "Empresa", "CNPJ", "Contato", "Endereço", "Situação", "Financeiro", "Boletos")]
    linhas = [cab]
    for n, e in enumerate(empresas, 1):
        contato = "<br/>".join(esc(x) for x in (e.get("email"), fone_fmt(e.get("celular")), fone_fmt(e.get("fone"))) if x)
        rua = ", ".join(x for x in (e.get("rua"), e.get("numero")) if x)
        cid = " · ".join(x for x in (e.get("bairro"), (e.get("cidade") or "") + (f"/{e['estado']}" if e.get("estado") else ""), cep_fmt(e.get("cep"))) if x)
        s = e["situacao_financeira"]
        det = []
        if e["fin_vencido_qtd"]:
            det.append(f"{e['fin_vencido_qtd']} vencido(s): <b>{esc(brl(e['fin_vencido_centavos']))}</b>")
        if e["fin_a_vencer_qtd"]:
            det.append(f"{e['fin_a_vencer_qtd']} a vencer: {esc(brl(e['fin_a_vencer_centavos']))}<br/>próx.: {esc(data_br(e['fin_proximo_vencimento']))}")
        if e["fin_pago_qtd"]:
            det.append(f"{e['fin_pago_qtd']} paga(s)")
        linhas.append([Paragraph(str(n), st["s"]),
                       Paragraph(f"<b>{esc(e['nome'])}</b>" + (f"<br/>{esc(e['nome_fantasia'])}" if e.get("nome_fantasia") else ""), st["s"]),
                       Paragraph(esc(cnpj_fmt(e.get("cnpj"))) or "—", st["s"]), Paragraph(contato or "—", st["s"]),
                       Paragraph(f"{esc(rua) or '—'}<br/>{esc(cid)}", st["s"]), Paragraph(esc(e.get("situacao_nome") or "—"), st["s"]),
                       Paragraph(f"<font color='{COR_FIN[s]}'><b>{esc(FIN_ROTULO[s])}</b></font>", st["s"]),
                       Paragraph("<br/>".join(det) or "—", st["s"])])
    larg = [8 * mm, 52 * mm, 30 * mm, 42 * mm, 50 * mm, 22 * mm, 26 * mm]
    tab = Table(linhas, colWidths=larg + [LARG - sum(larg)], repeatRows=1)
    tab.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), PRINCIPAL), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#ddd4c2")),
                             ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8f5ee")]),
                             ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3), ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3)]))
    el.append(tab)
    doc.build(el, onFirstPage=rodape, onLaterPages=rodape)
    return buf.getvalue()
