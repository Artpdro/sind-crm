"""PDF de resumo individual da empresa (retrato): cadastro, situação financeira, boletos, histórico financeiro e de contatos.
Somente leitura: monta o documento a partir de dados já carregados."""
import io

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.modules.asaas.situacao import ROTULO as FIN_ROTULO
from app.modules.exportacao.rotulos import EVENTO_PT, FORMA_PT, GRUPO_PT, STATUS_PT, brl, data_br
from app.modules.relatorios import pdf as base
from app.modules.relatorios.pdf import DOURADO, PRINCIPAL, TIPOS, cep_fmt, cnpj_fmt, data_local, esc, fone_fmt, limpar

LARG = A4[0] - 30 * mm
COR_FIN = {"em_debito": "#a33b2d", "a_vencer": "#84662f", "em_dia": "#2f6b3f", "sem_vinculo": "#77716a"}
COR_GRUPO = {"pendente": "#84662f", "vencida": "#a33b2d", "paga": "#2f6b3f", "estornada": "#5b5650", "cancelada": "#77716a"}
RF = {"ativa": "Ativa", "inapta": "Inapta", "inativa": "Inativa/baixada", "desconhecida": "Situação não reconhecida"}
MAX_COB, MAX_HIST, MAX_INT = 150, 40, 30


def _tabela(linhas, larguras, st, cabecalho=True):
    t = Table(linhas, colWidths=larguras, repeatRows=1 if cabecalho else 0)
    estilo = [("VALIGN", (0, 0), (-1, -1), "TOP"), ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#ddd4c2")),
              ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3), ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4)]
    if cabecalho:
        estilo += [("BACKGROUND", (0, 0), (-1, 0), PRINCIPAL), ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8f5ee")])]
    t.setStyle(TableStyle(estilo))
    return t


def gerar(*, e: dict, fin: dict, cobrancas: list[dict], historico: list[dict], interacoes: list[dict], n_interacoes: int, totais_fin: dict,
          usuario: str, agora: str, sindicato: str | None = None) -> bytes:
    st = base._estilos()
    buf = io.BytesIO()

    def rodape(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7); canvas.setFillColor(colors.HexColor("#555555"))
        canvas.drawString(15 * mm, 9 * mm, limpar(f"Tavares de Melo Advogados Associados{base._sind(sindicato)} · Resumo da empresa · emitido em {agora} por {usuario}"))
        canvas.drawRightString(A4[0] - 15 * mm, 9 * mm, f"Página {doc.page}")
        canvas.setStrokeColor(DOURADO); canvas.setLineWidth(1.2)
        canvas.line(15 * mm, A4[1] - 12 * mm, A4[0] - 15 * mm, A4[1] - 12 * mm)
        canvas.restoreState()

    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=17 * mm, bottomMargin=15 * mm,
                            title=limpar(f"Resumo — {e['nome']}"), author="Tavares de Melo Advogados Associados", subject="Resumo da empresa")
    el: list = base._cabecalho("Resumo da empresa", agora, usuario, st, sindicato)
    s = fin["situacao_financeira"]
    el.append(Paragraph(f"<b>{esc(e['nome'])}</b>" + (f" — {esc(e['nome_fantasia'])}" if e.get("nome_fantasia") else ""), st["h2"]))
    el.append(Paragraph(f"CNPJ {esc(cnpj_fmt(e.get('cnpj'))) or 'não informado'} · Situação financeira: "
                        f"<font color='{COR_FIN[s]}'><b>{esc(FIN_ROTULO[s])}</b></font>", st["n"]))

    # 1) Dados cadastrais
    el.append(Paragraph("1. Dados cadastrais", st["h2"]))
    rua = ", ".join(x for x in (e.get("rua"), e.get("numero"), e.get("complemento")) if x)
    cidade = " · ".join(x for x in (e.get("bairro"), (e.get("cidade") or "") + (f"/{e['estado']}" if e.get("estado") else ""), cep_fmt(e.get("cep"))) if x)
    extras = ", ".join(x for x in (e.get("emails_adicionais") or []))
    cad = [("Razão social", e["nome"]), ("Nome fantasia", e.get("nome_fantasia")), ("CNPJ", cnpj_fmt(e.get("cnpj"))),
           ("Situação cadastral", e.get("situacao_nome")), ("Porte", e.get("porte_nome")), ("Tipo de empresa", e.get("tipo_nome")),
           ("Grupos", ", ".join(c["nome"] for c in e.get("categorias", []))), ("E-mail", e.get("email")), ("E-mails adicionais", extras),
           ("Celular", fone_fmt(e.get("celular"))), ("Telefone", fone_fmt(e.get("fone"))), ("Endereço", rua), ("Bairro / cidade / CEP", cidade),
           ("Receita Federal", (RF.get(e.get("receita_classificacao")) or "") + (f" ({e['receita_situacao']})" if e.get("receita_situacao") else "")),
           ("Localização no mapa", base.GEO.get(e.get("geocode_status"), "")),
           ("Cadastrada em", data_local(e.get("created_at"))), ("Última alteração", data_local(e.get("updated_at")))]
    for c in e.get("campos", []):
        v = c.get("valor")
        if v not in (None, ""):
            cad.append((c["rotulo"], ("Sim" if v else "Não") if isinstance(v, bool) else data_br(v) if c["tipo"] == "data" else str(v)))
    if e.get("informacoes_adicionais"):
        cad.append(("Informações adicionais", e["informacoes_adicionais"][:1500] + ("…" if len(e["informacoes_adicionais"]) > 1500 else "")))
    el.append(_tabela([[Paragraph(f"<b>{esc(k)}</b>", st["s"]), Paragraph(esc(v) or "—", st["s"])] for k, v in cad if v not in (None,)], [42 * mm, LARG - 42 * mm], st, False))

    # 2) Situação financeira atual
    el.append(Paragraph("2. Situação financeira atual", st["h2"]))
    if s == "sem_vinculo":
        el.append(Paragraph("Esta empresa ainda não está habilitada para cobranças (sem vínculo financeiro): não há informações financeiras a apresentar.", st["n"]))
    else:
        kp = [[Paragraph(f"<b>{x}</b>", st["cab"]) for x in ("Vencidas", "A vencer", "Pagas", "Estornadas", "Canceladas")],
              [Paragraph(f"<font color='{COR_GRUPO['vencida']}'><b>{esc(brl(fin['fin_vencido_centavos']))}</b></font><br/>{fin['fin_vencido_qtd']} cobrança(s)", st["n"]),
               Paragraph(f"<font color='{COR_GRUPO['pendente']}'><b>{esc(brl(fin['fin_a_vencer_centavos']))}</b></font><br/>{fin['fin_a_vencer_qtd']} cobrança(s)"
                         + (f"<br/>próximo: {esc(data_br(fin['fin_proximo_vencimento']))}" if fin.get("fin_proximo_vencimento") else ""), st["n"]),
               Paragraph(f"<font color='{COR_GRUPO['paga']}'><b>{esc(brl(fin['fin_pago_centavos']))}</b></font><br/>{fin['fin_pago_qtd']} cobrança(s)", st["n"]),
               Paragraph(f"<b>{esc(brl(totais_fin['estornada']['valor_centavos']))}</b><br/>{totais_fin['estornada']['quantidade']} cobrança(s)", st["n"]),
               Paragraph(f"<b>{totais_fin['canceladas']}</b> cobrança(s)", st["n"])]]
        el.append(_tabela(kp, [LARG / 5] * 5, st))

    # 3) Boletos / cobranças
    el.append(Paragraph("3. Histórico de boletos e cobranças", st["h2"]))
    if not cobrancas:
        el.append(Paragraph("Nenhuma cobrança registrada.", st["n"]))
    else:
        cab = [Paragraph(x, st["cab"]) for x in ("Descrição", "Forma", "Emissão", "Vencimento", "Valor", "Pagamento", "Situação")]
        linhas = [cab]
        for c in cobrancas[:MAX_COB]:
            g = c["grupo"]
            parc = f" (parcela {c['numero_parcela']})" if c.get("numero_parcela") else ""
            linhas.append([Paragraph(esc((c.get("descricao") or "—") + parc), st["s"]), Paragraph(esc(FORMA_PT.get(c["forma"], c["forma"])), st["s"]),
                           Paragraph(esc(data_br(c.get("data_emissao"))), st["s"]), Paragraph(esc(data_br(c["vencimento"])), st["s"]),
                           Paragraph(esc(brl(c["valor_centavos"])), st["s"]), Paragraph(esc(data_br(c.get("data_pagamento"))), st["s"]),
                           Paragraph(f"<font color='{COR_GRUPO[g]}'><b>{esc(GRUPO_PT[g])}</b></font><br/>{esc(STATUS_PT.get(c['status'], c['status']))}", st["s"])])
        el.append(_tabela(linhas, [47 * mm, 15 * mm, 20 * mm, 21 * mm, 24 * mm, 20 * mm, LARG - 147 * mm], st))
        if len(cobrancas) > MAX_COB:
            el.append(Paragraph(f"Exibindo as {MAX_COB} cobranças mais recentes de {len(cobrancas)}.", st["muted"]))

    # 4) Histórico financeiro (movimentações)
    el.append(Paragraph("4. Movimentações financeiras registradas", st["h2"]))
    if not historico:
        el.append(Paragraph("Nenhuma movimentação registrada.", st["n"]))
    else:
        linhas = [[Paragraph(x, st["cab"]) for x in ("Data", "Evento", "Cobrança", "Situação", "Por")]]
        for h in historico[:MAX_HIST]:
            linhas.append([Paragraph(esc(data_local(h.get("created_at"))), st["s"]), Paragraph(esc(EVENTO_PT.get(h.get("evento"), h.get("evento"))), st["s"]),
                           Paragraph(esc(h.get("descricao") or h.get("cobranca_id") or "—"), st["s"]),
                           Paragraph(esc(STATUS_PT.get(h.get("status_depois") or "", h.get("status_depois") or "—")), st["s"]), Paragraph(esc(h.get("usuario") or "automático"), st["s"])])
        el.append(_tabela(linhas, [30 * mm, 38 * mm, 52 * mm, 36 * mm, LARG - 156 * mm], st))
        if len(historico) > MAX_HIST:
            el.append(Paragraph(f"Exibindo as {MAX_HIST} movimentações mais recentes.", st["muted"]))

    # 5) Contatos / interações
    el.append(Paragraph("5. Histórico de contatos e visitas", st["h2"]))
    if not interacoes:
        el.append(Paragraph("Nenhuma interação registrada.", st["n"]))
    else:
        linhas = [[Paragraph(x, st["cab"]) for x in ("Data", "Tipo", "Descrição", "Por", "Anexos")]]
        for i in interacoes:
            linhas.append([Paragraph(esc(data_local(i["data_interacao"])), st["s"]), Paragraph(esc(TIPOS.get(i["tipo"], i["tipo"])), st["s"]),
                           Paragraph(esc((i["descricao"] or "")[:400]), st["s"]), Paragraph(esc(i["usuario"]), st["s"]), Paragraph(str(len(i.get("anexos", []))), st["s"])])
        el.append(_tabela(linhas, [30 * mm, 24 * mm, LARG - 100 * mm, 28 * mm, 18 * mm], st))
        if n_interacoes > len(interacoes):
            el.append(Paragraph(f"Exibindo as {len(interacoes)} interações mais recentes de {n_interacoes}.", st["muted"]))
    doc.build(el, onFirstPage=rodape, onLaterPages=rodape)
    return buf.getvalue()
