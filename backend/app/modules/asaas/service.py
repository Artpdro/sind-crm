"""Regras da integração com o Asaas: o Asaas é a FONTE dos dados cadastrais e financeiros; o banco local guarda uma cópia
sincronizada (consulta rápida), o vínculo entre IDs e os dados que só o sistema tem (grupos, interações, mapa, anexos...).

Regras de conflito (cadastro): valor NÃO vazio do Asaas vence o local; campo vazio no Asaas NUNCA apaga o dado local.
Empresas são identificadas por CNPJ (14 dígitos). Clientes com CPF ou sem documento são listados como ignorados.
Dinheiro: sempre em CENTAVOS (inteiro) no banco."""
import json
import logging
import threading
import urllib.parse
from datetime import date
from decimal import Decimal, InvalidOperation

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from app import timeutil
from app.modules.asaas.client import HOST_DOC, AsaasClient, AsaasErro, AsaasIndisponivel
from app.modules.companies import normalizers as nz

log = logging.getLogger("asaas")

PAGO = {"RECEIVED", "CONFIRMED", "RECEIVED_IN_CASH", "DUNNING_RECEIVED"}
VENCIDO = {"OVERDUE", "DUNNING_REQUESTED"}
PENDENTE = {"PENDING", "AWAITING_RISK_ANALYSIS"}
ESTORNADO = {"REFUNDED", "REFUND_REQUESTED", "REFUND_IN_PROGRESS", "CHARGEBACK_REQUESTED", "CHARGEBACK_DISPUTE",
             "AWAITING_CHARGEBACK_REVERSAL"}
EDITAVEL = {"PENDING", "OVERDUE"}  # a API só altera cobrança aguardando pagamento ou vencida

EVENTOS_PAGAMENTO = ("PAYMENT_CREATED", "PAYMENT_UPDATED", "PAYMENT_CONFIRMED", "PAYMENT_RECEIVED", "PAYMENT_OVERDUE",
                     "PAYMENT_DELETED", "PAYMENT_RESTORED", "PAYMENT_REFUNDED", "PAYMENT_PARTIALLY_REFUNDED")

CAMPOS_CADASTRO = ("nome", "nome_fantasia", "email", "emails_adicionais", "celular", "fone", "cep", "rua", "numero",
                   "complemento", "bairro", "cidade", "estado")
CAMPOS_ENDERECO = ("cep", "rua", "numero", "complemento", "bairro", "cidade", "estado")
# campos que o sistema ENVIA ao Asaas quando a empresa vinculada é editada (cidade/estado o Asaas deriva do CEP)
CAMPOS_ENVIADOS = ("nome", "nome_fantasia", "email", "emails_adicionais", "celular", "fone", "cep", "rua", "numero", "complemento", "bairro")


def agora() -> str:
    return timeutil.now()


def centavos(v) -> int | None:
    if v is None or v == "":
        return None
    try:
        return int((Decimal(str(v)) * 100).to_integral_value())
    except (InvalidOperation, ValueError):
        return None


def grupo_status(status: str, removida: bool = False) -> str:
    if removida:
        return "cancelada"
    if status in PAGO:
        return "paga"
    if status in VENCIDO:
        return "vencida"
    if status in ESTORNADO:
        return "estornada"
    return "pendente"


def _link_ok(url) -> str | None:
    """Só guarda links https do domínio do Asaas (o conteúdo vem de fora: nunca confiar em javascript:/outros hosts)."""
    try:
        u = urllib.parse.urlparse(url or "")
    except ValueError:
        return None
    return url if u.scheme == "https" and u.hostname and HOST_DOC.match(u.hostname.lower()) else None


def _json(v) -> str | None:
    return json.dumps(v, ensure_ascii=False) if v else None


def _t(v, n: int) -> str | None:
    v = (str(v).strip() if v is not None else "")[:n]
    return v or None


# ═════════════════════════ CLIENTES ═════════════════════════
def mapear_cliente(c: dict) -> tuple[dict | None, str | None]:
    """Cliente do Asaas → campos da empresa. Retorna (dados, None) ou (None, motivo_de_ignorar)."""
    doc = nz.digits_only(c.get("cpfCnpj"))
    if not doc:
        return None, "sem_documento"
    if len(doc) == 11:
        return None, "cpf"
    if len(doc) != 14 or not nz.cnpj_dv_valid(doc):
        return None, "cnpj_invalido"

    def tel(v):
        try:
            return nz.normalize_phone(v)
        except ValueError:
            return None

    try:
        cep = nz.normalize_cep(c.get("postalCode"))
    except ValueError:
        cep = None
    cidade = c.get("cityName") or (c.get("city") if isinstance(c.get("city"), str) and not str(c.get("city")).isdigit() else None)
    estado = nz.normalize_estado(c.get("state"))
    extras = [e.strip() for e in str(c.get("additionalEmails") or "").replace(";", ",").split(",") if e.strip()][:20]
    nome = _t(c.get("name"), 300)
    if not nome:
        return None, "sem_nome"
    return {"cnpj": doc, "nome": nome, "nome_fantasia": _t(c.get("company"), 300), "email": _t(c.get("email"), 320),
            "emails_adicionais": [e[:320] for e in extras], "celular": tel(c.get("mobilePhone")), "fone": tel(c.get("phone")),
            "cep": cep, "rua": _t(c.get("address"), 300), "numero": _t(c.get("addressNumber"), 60),
            "complemento": _t(c.get("complement"), 300), "bairro": _t(c.get("province"), 150), "cidade": _t(cidade, 150),
            "estado": estado if estado and len(estado) == 2 and estado.isalpha() else None}, None


def _vinculo(db: Connection, sid: int, asaas_id: str, empresa_id: int, doc: str, payload: dict) -> None:
    db.execute(text(
        "INSERT INTO asaas_clientes (sindicato_id, asaas_id, empresa_id, cpf_cnpj, removido_no_asaas, payload, sincronizado_em) "
        "VALUES (:s, :a, :e, :d, 0, :p, :now) ON CONFLICT(sindicato_id, asaas_id) DO UPDATE SET empresa_id = excluded.empresa_id, "
        "cpf_cnpj = excluded.cpf_cnpj, removido_no_asaas = 0, payload = excluded.payload, sincronizado_em = excluded.sincronizado_em"),
        {"s": sid, "a": asaas_id, "e": empresa_id, "d": doc, "p": json.dumps(c_sem_excesso(payload), ensure_ascii=False), "now": agora()})


def c_sem_excesso(d: dict) -> dict:
    return d if len(json.dumps(d, default=str)) < 20000 else {"id": d.get("id")}


def upsert_cliente(db: Connection, sid: int, c: dict, uid: int | None, r: dict) -> int | None:
    """Cria/atualiza/vincula UMA empresa a partir de um cliente do Asaas. Devolve o id da empresa (ou None se ignorado)."""
    aid = c.get("id")
    dados, motivo = mapear_cliente(c)
    if not aid or motivo:
        r["ignoradas"][motivo or "sem_id"] = r["ignoradas"].get(motivo or "sem_id", 0) + 1
        if len(r["ignoradas_exemplos"]) < 50:
            r["ignoradas_exemplos"].append({"asaas_id": aid, "nome": _t(c.get("name"), 80), "motivo": motivo or "sem_id"})
        return None
    doc = dados["cnpj"]
    vinc = db.execute(text("SELECT empresa_id FROM asaas_clientes WHERE sindicato_id = :s AND asaas_id = :a"), {"s": sid, "a": aid}).first()
    emp = db.execute(text("SELECT id, deleted_at FROM empresas WHERE sindicato_id = :s AND " + ("id = :i" if vinc else "cnpj = :i")),  # nosec B608 (fragmentos fixos)
                     {"s": sid, "i": vinc[0] if vinc else doc}).mappings().first()
    if emp and emp["deleted_at"]:
        r["ignoradas"]["excluida_localmente"] = r["ignoradas"].get("excluida_localmente", 0) + 1
        if len(r["ignoradas_exemplos"]) < 50:
            r["ignoradas_exemplos"].append({"asaas_id": aid, "nome": _t(c.get("name"), 80), "motivo": "excluida_localmente"})
        return None
    if emp and not vinc:
        outro = db.execute(text("SELECT asaas_id FROM asaas_clientes WHERE sindicato_id = :s AND empresa_id = :e"), {"s": sid, "e": emp["id"]}).first()
        if outro and outro[0] != aid:  # dois clientes do Asaas com o mesmo CNPJ: o primeiro fica, o resto é só relatado
            r["ignoradas"]["cnpj_duplicado_no_asaas"] = r["ignoradas"].get("cnpj_duplicado_no_asaas", 0) + 1
            if len(r["ignoradas_exemplos"]) < 50:
                r["ignoradas_exemplos"].append({"asaas_id": aid, "nome": _t(c.get("name"), 80), "motivo": "cnpj_duplicado_no_asaas"})
            return None
    if emp:
        eid = emp["id"]
        atual = db.execute(text("SELECT * FROM empresas WHERE id = :i AND sindicato_id = :s"), {"i": eid, "s": sid}).mappings().first()
        novo, mudou, end_mudou = {}, False, False
        for k in CAMPOS_CADASTRO:
            v = dados[k]
            if k == "emails_adicionais":
                v = json.dumps(v) if v else None
                antigo = atual[k]
            else:
                antigo = atual[k]
            if v is not None and v != antigo:
                novo[k] = v
                mudou = True
                end_mudou = end_mudou or k in CAMPOS_ENDERECO
        if mudou:
            sets = ", ".join(f"{k} = :{k}" for k in novo)  # nosec B608 - nomes vêm da lista fixa CAMPOS_CADASTRO
            extra = ""
            if "numero" in novo:
                extra += ", numero_base = :nb"
                novo["nb"] = nz.numero_base(novo["numero"])
            if end_mudou:
                extra += ", geocode_status = 'pendente', geocode_erro = NULL, geocode_desatualizada = (latitude IS NOT NULL)"
            db.execute(text(f"UPDATE empresas SET {sets}{extra}, version = version + 1 WHERE id = :id AND sindicato_id = :sid"), {**novo, "id": eid, "sid": sid})  # nosec B608
            r["atualizadas"] += 1
            r["_endereco"] = r.get("_endereco", False) or end_mudou
        else:
            r["iguais"] += 1
        if not vinc:
            r["vinculadas"] += 1
    else:
        eid = db.execute(text(
            "INSERT INTO empresas (sindicato_id, nome, nome_fantasia, cnpj, email, emails_adicionais, celular, fone, cep, rua, numero, numero_base, "
            "complemento, bairro, cidade, estado, created_by, updated_by) VALUES (:sid, :nome, :nome_fantasia, :cnpj, :email, :emails_adicionais, "
            ":celular, :fone, :cep, :rua, :numero, :nb, :complemento, :bairro, :cidade, :estado, :uid, :uid) RETURNING id"),
            {**dados, "emails_adicionais": json.dumps(dados["emails_adicionais"]), "nb": nz.numero_base(dados["numero"]), "uid": uid, "sid": sid}).scalar_one()
        r["criadas"] += 1
        r["_endereco"] = True
    _vinculo(db, sid, aid, eid, doc, c)
    return eid


def novo_resumo() -> dict:
    return {"total_asaas": 0, "criadas": 0, "atualizadas": 0, "iguais": 0, "vinculadas": 0, "removidos_no_asaas": 0,
            "ignoradas": {}, "ignoradas_exemplos": []}


def _acordar_automaticos() -> None:
    try:
        from app.modules.geocoding.auto import auto
        from app.modules.receita.auto import auto_receita
        auto.acordar()
        auto_receita.acordar()
    except Exception:  # nosec B110 - só acorda as filas; nunca pode quebrar a sincronização
        pass


def sync_clientes(db: Connection, sid: int, cli: AsaasClient, uid: int | None = None) -> dict:
    """Importa/atualiza TODOS os clientes do Asaas (todas as páginas). Prevenção de duplicados: por ID do Asaas e por CNPJ."""
    r = novo_resumo()
    vistos: set[str] = set()
    for pagina in cli.listar_clientes():
        for c in pagina:
            r["total_asaas"] += 1
            if c.get("id"):
                vistos.add(c["id"])
            if c.get("deleted"):
                continue
            upsert_cliente(db, sid, c, uid, r)
        db.commit()
    # varredura completa terminou: clientes vinculados que sumiram da lista foram removidos no Asaas (a empresa local é mantida)
    for (aid,) in db.execute(text("SELECT asaas_id FROM asaas_clientes WHERE sindicato_id = :s AND removido_no_asaas = 0"), {"s": sid}).all():
        if aid not in vistos:
            db.execute(text("UPDATE asaas_clientes SET removido_no_asaas = 1 WHERE sindicato_id = :s AND asaas_id = :a"), {"s": sid, "a": aid})
            r["removidos_no_asaas"] += 1
    db.commit()
    if r.pop("_endereco", False):
        _acordar_automaticos()
    return r


def vinculo_da_empresa(db: Connection, sid: int, empresa_id: int) -> dict | None:
    row = db.execute(text("SELECT asaas_id, removido_no_asaas, sincronizado_em FROM asaas_clientes WHERE sindicato_id = :s AND empresa_id = :e"),
                     {"s": sid, "e": empresa_id}).mappings().first()
    return dict(row) if row else None


def _corpo_cliente(e: dict, criando: bool) -> dict:
    corpo = {"name": e["nome"]}
    if criando:
        corpo["cpfCnpj"] = e["cnpj"]
        corpo["externalReference"] = str(e["id"])
    pares = {"company": e.get("nome_fantasia"), "email": e.get("email"), "address": e.get("rua"), "addressNumber": e.get("numero"),
             "complement": e.get("complemento"), "province": e.get("bairro")}
    emails = e.get("emails_adicionais") or []
    if isinstance(emails, str):
        emails = json.loads(emails or "[]")
    if emails:
        pares["additionalEmails"] = ",".join(emails)
    if e.get("cep") and len(e["cep"]) == 8:
        pares["postalCode"] = e["cep"]
    if e.get("celular") and len(e["celular"]) in (10, 11):
        pares["mobilePhone"] = e["celular"]
    if e.get("fone") and len(e["fone"]) in (10, 11):
        pares["phone"] = e["fone"]
    corpo.update({k: v for k, v in pares.items() if v})
    return corpo


def enviar_empresa(db: Connection, sid: int, cli: AsaasClient, empresa_id: int, uid: int | None) -> dict:
    """Garante que a empresa exista no Asaas SEM duplicar: já vinculada → atualiza; senão procura pelo CNPJ no Asaas
    (vincula) e só se não achar cria o cliente. Devolve {acao: vinculada|criada|atualizada, asaas_id}."""
    e = db.execute(text("SELECT * FROM empresas WHERE id = :i AND sindicato_id = :s AND deleted_at IS NULL"), {"i": empresa_id, "s": sid}).mappings().first()
    if not e:
        raise AsaasErro(404, "Empresa não encontrada.")
    e = dict(e)
    if not e["cnpj"]:
        raise AsaasErro(422, "A empresa precisa ter CNPJ para ser enviada ao Asaas.")
    v = vinculo_da_empresa(db, sid, empresa_id)
    if v:
        c = cli.atualizar_cliente(v["asaas_id"], _corpo_cliente(e, False))
        acao = "atualizada"
    else:
        achado = None
        for pagina in cli.listar_clientes(cpfCnpj=e["cnpj"]):
            achado = next((x for x in pagina if not x.get("deleted")), None)
            if achado:
                break
        if achado:
            c, acao = achado, "vinculada"
        else:
            c, acao = cli.criar_cliente(_corpo_cliente(e, True)), "criada"
        outro = db.execute(text("SELECT empresa_id FROM asaas_clientes WHERE sindicato_id = :s AND asaas_id = :a"), {"s": sid, "a": c["id"]}).first()
        if outro and outro[0] != empresa_id:
            raise AsaasErro(409, "Este cliente do Asaas já está vinculado a outra empresa.")
    _vinculo(db, sid, c["id"], empresa_id, e["cnpj"], c)
    if acao == "vinculada":  # Asaas é a fonte: traz os dados dele para a empresa
        r = novo_resumo()
        upsert_cliente(db, sid, c, uid, r)
        if r.pop("_endereco", False):
            _acordar_automaticos()
    db.commit()
    return {"acao": acao, "asaas_id": c["id"]}


def atualizar_cliente_no_asaas(db: Connection, sid: int, cli: AsaasClient, empresa_id: int, novo: dict) -> None:
    """Edição de empresa vinculada: o Asaas é atualizado PRIMEIRO; se ele recusar, nada é salvo localmente."""
    v = vinculo_da_empresa(db, sid, empresa_id)
    if not v:
        return
    cli.atualizar_cliente(v["asaas_id"], _corpo_cliente({**novo, "id": empresa_id}, False))


# ═════════════════════════ COBRANÇAS ═════════════════════════
def _garantir_parcelamento(db: Connection, sid: int, cli: AsaasClient | None, iid: str, empresa_id: int, uid: int | None = None) -> None:
    if db.execute(text("SELECT 1 FROM asaas_parcelamentos WHERE sindicato_id = :s AND asaas_id = :i"), {"s": sid, "i": iid}).first():
        return
    p: dict = {"id": iid}
    if cli:
        try:
            p = cli.obter_parcelamento(iid)
        except (AsaasErro, AsaasIndisponivel):
            p = {"id": iid}  # o resumo do parcelamento chega na próxima sincronização
    db.execute(text(
        "INSERT OR IGNORE INTO asaas_parcelamentos (sindicato_id, asaas_id, empresa_id, parcelas, valor_parcela_centavos, valor_total_centavos, "
        "descricao, forma, primeiro_vencimento, payload, sincronizado_em, created_by) VALUES (:s, :i, :e, :n, :vp, :vt, :d, :f, :pv, :p, :now, :u)"),
        {"s": sid, "i": iid, "e": empresa_id, "n": p.get("installmentCount"), "vp": centavos(p.get("value")), "vt": centavos(p.get("totalValue")),
         "d": _t(p.get("description"), 500), "f": p.get("billingType"), "pv": p.get("dateCreated"),
         "p": json.dumps({k: p.get(k) for k in ("id", "installmentCount", "value", "totalValue", "billingType")}), "now": agora(), "u": uid})


def upsert_cobranca(db: Connection, sid: int, p: dict, origem: str, evento: str | None = None, uid: int | None = None,
                    cli: AsaasClient | None = None, empresa_id: int | None = None) -> str | None:
    """Grava/atualiza uma cobrança e registra no histórico o que mudou. Devolve 'criada'/'alterada'/'igual' ou None se o
    cliente não é uma empresa conhecida."""
    pid = p.get("id")
    if not pid or not p.get("dueDate"):
        return None
    if empresa_id is None:
        row = db.execute(text("SELECT empresa_id FROM asaas_clientes WHERE sindicato_id = :s AND asaas_id = :a"), {"s": sid, "a": p.get("customer")}).first()
        if not row:
            return None
        empresa_id = row[0]
    if p.get("installment"):
        _garantir_parcelamento(db, sid, cli, p["installment"], empresa_id, uid)
    d = {"sid": sid, "id": pid, "e": empresa_id, "par": p.get("installment") or None, "np": p.get("installmentNumber"),
         "forma": p.get("billingType") or "UNDEFINED", "st": p.get("status") or "PENDING", "v": centavos(p.get("value")) or 0,
         "vl": centavos(p.get("netValue")), "vo": centavos(p.get("originalValue")), "venc": p["dueDate"],
         "vorig": p.get("originalDueDate"), "em": p.get("dateCreated"), "pg": p.get("paymentDate") or p.get("clientPaymentDate"),
         "cr": p.get("creditDate"), "desc": _t(p.get("description"), 500), "ref": _t(p.get("externalReference"), 100),
         "fat": _link_ok(p.get("invoiceUrl")), "bol": _link_ok(p.get("bankSlipUrl")), "nn": _t(p.get("nossoNumero"), 40),
         "dc": _json(p.get("discount")), "jr": _json(p.get("interest")), "mu": _json(p.get("fine")),
         "rem": int(bool(p.get("deleted"))), "pl": json.dumps(p, ensure_ascii=False, default=str)[:30000], "now": agora(), "u": uid}
    ant = db.execute(text("SELECT status, valor_centavos, vencimento, removida FROM asaas_cobrancas WHERE sindicato_id = :sid AND asaas_id = :i"), {"sid": sid, "i": pid}).mappings().first()
    db.execute(text(
        "INSERT INTO asaas_cobrancas (sindicato_id, asaas_id, empresa_id, parcelamento_id, numero_parcela, forma, status, valor_centavos, "
        "valor_liquido_centavos, valor_original_centavos, vencimento, vencimento_original, data_emissao, data_pagamento, data_credito, "
        "descricao, referencia_externa, link_fatura, link_boleto, nosso_numero, desconto, juros, multa, removida, payload, sincronizado_em, created_by) "
        "VALUES (:sid, :id, :e, :par, :np, :forma, :st, :v, :vl, :vo, :venc, :vorig, :em, :pg, :cr, :desc, :ref, :fat, :bol, :nn, :dc, :jr, :mu, :rem, :pl, :now, :u) "
        "ON CONFLICT(sindicato_id, asaas_id) DO UPDATE SET empresa_id = excluded.empresa_id, parcelamento_id = excluded.parcelamento_id, "
        "numero_parcela = excluded.numero_parcela, forma = excluded.forma, status = excluded.status, valor_centavos = excluded.valor_centavos, "
        "valor_liquido_centavos = excluded.valor_liquido_centavos, valor_original_centavos = excluded.valor_original_centavos, "
        "vencimento = excluded.vencimento, vencimento_original = excluded.vencimento_original, data_emissao = excluded.data_emissao, "
        "data_pagamento = excluded.data_pagamento, data_credito = excluded.data_credito, descricao = excluded.descricao, "
        "referencia_externa = excluded.referencia_externa, link_fatura = excluded.link_fatura, link_boleto = excluded.link_boleto, "
        "nosso_numero = excluded.nosso_numero, desconto = excluded.desconto, juros = excluded.juros, multa = excluded.multa, "
        "removida = excluded.removida, payload = excluded.payload, sincronizado_em = excluded.sincronizado_em"), d)
    nome_evento = evento or ("SINCRONIZACAO" if origem == "sincronizacao" else "ATUALIZADA")
    if not ant:
        _hist(db, sid, pid, empresa_id, origem, evento or "CRIADA", None, d["st"], None, d["v"], None, d["venc"], uid)
        return "criada"
    mudou = (ant["status"] != d["st"] or ant["valor_centavos"] != d["v"] or ant["vencimento"] != d["venc"] or ant["removida"] != d["rem"])
    if mudou:
        if ant["removida"] != d["rem"]:
            nome_evento = "REMOVIDA" if d["rem"] else "RESTAURADA"
        _hist(db, sid, pid, empresa_id, origem, nome_evento, ant["status"], d["st"], ant["valor_centavos"], d["v"], ant["vencimento"], d["venc"], uid)
        return "alterada"
    return "igual"


def _hist(db, sid, pid, eid, origem, evento, sa, sd, va, vd, da, dd, uid) -> None:
    db.execute(text(
        "INSERT INTO asaas_cobranca_historico (sindicato_id, cobranca_id, empresa_id, origem, evento, status_antes, status_depois, valor_antes, "
        "valor_depois, vencimento_antes, vencimento_depois, usuario_id) VALUES (:s, :p, :e, :o, :ev, :sa, :sd, :va, :vd, :da, :dd, :u)"),
        {"s": sid, "p": pid, "e": eid, "o": origem, "ev": evento, "sa": sa, "sd": sd, "va": va, "vd": vd, "da": da, "dd": dd, "u": uid})


def sync_cobrancas(db: Connection, sid: int, cli: AsaasClient, empresa_id: int | None = None, uid: int | None = None, origem: str = "sincronizacao") -> dict:
    """Baixa as cobranças (todas as páginas): de UMA empresa (filtro customer) ou de todas. Cobrança que sumiu da lista
    completa foi removida no Asaas e fica marcada como cancelada (o histórico é mantido)."""
    r = {"total_asaas": 0, "criadas": 0, "alteradas": 0, "iguais": 0, "sem_cliente_local": 0, "marcadas_removidas": 0}
    filtros = {}
    if empresa_id is not None:
        v = vinculo_da_empresa(db, sid, empresa_id)
        if not v:
            raise AsaasErro(409, "Esta empresa ainda não está vinculada ao Asaas.")
        filtros["customer"] = v["asaas_id"]
    vistos: set[str] = set()
    for pagina in cli.listar_cobrancas(**filtros):
        for p in pagina:
            r["total_asaas"] += 1
            if p.get("id"):
                vistos.add(p["id"])
            res = upsert_cobranca(db, sid, p, origem, uid=uid, cli=cli, empresa_id=empresa_id)
            if res is None:
                r["sem_cliente_local"] += 1
            else:
                r[{"criada": "criadas", "alterada": "alteradas", "igual": "iguais"}[res]] += 1
        db.commit()
    q = "SELECT asaas_id, empresa_id, status, valor_centavos, vencimento FROM asaas_cobrancas WHERE sindicato_id = :s AND removida = 0"
    pr = {"s": sid}
    if empresa_id is not None:
        q += " AND empresa_id = :e"
        pr["e"] = empresa_id
    for c in db.execute(text(q), pr).mappings().all():
        if c["asaas_id"] not in vistos:
            db.execute(text("UPDATE asaas_cobrancas SET removida = 1, sincronizado_em = :n WHERE sindicato_id = :s AND asaas_id = :i"), {"n": agora(), "i": c["asaas_id"], "s": sid})
            _hist(db, sid, c["asaas_id"], c["empresa_id"], origem, "REMOVIDA", c["status"], c["status"], c["valor_centavos"], c["valor_centavos"],
                  c["vencimento"], c["vencimento"], uid)
            r["marcadas_removidas"] += 1
    db.commit()
    return r


# ───────── criar / editar / cancelar ─────────
def _bloco_extra(d: dict) -> dict:
    corpo = {}
    if d.get("desconto_valor"):
        corpo["discount"] = {"value": d["desconto_valor"], "dueDateLimitDays": d.get("desconto_dias") or 0,
                             "type": d.get("desconto_tipo") or "FIXED"}
    if d.get("juros_percentual"):
        corpo["interest"] = {"value": d["juros_percentual"]}
    if d.get("multa_valor"):
        corpo["fine"] = {"value": d["multa_valor"], "type": d.get("multa_tipo") or "PERCENTAGE"}
    return corpo


def criar_cobranca(db: Connection, sid: int, cli: AsaasClient, empresa_id: int, d: dict, uid: int) -> dict:
    """Cria a cobrança (boleto) NO ASAAS, vinculada ao cliente. Idempotente pela `chave` (UUID do formulário): repetir a
    mesma chave devolve a cobrança já criada, nunca uma segunda. Timeout/resposta incerta: confere no Asaas pela
    referência externa antes de qualquer nova tentativa."""
    v = vinculo_da_empresa(db, sid, empresa_id)
    if not v or v["removido_no_asaas"]:
        raise AsaasErro(409, "A empresa ainda não está no Asaas. Use “Enviar ao Asaas” na aba Financeiro.")
    chave = d["chave"]
    ref = f"tm-{chave}"
    try:
        db.execute(text("INSERT INTO asaas_criacoes (sindicato_id, chave, empresa_id, usuario_id, situacao) VALUES (:s, :c, :e, :u, 'criando')"),
                   {"s": sid, "c": chave, "e": empresa_id, "u": uid})
        db.commit()
    except IntegrityError:
        db.rollback()
        ex = db.execute(text("SELECT empresa_id, cobranca_id, situacao FROM asaas_criacoes WHERE sindicato_id = :s AND chave = :c"), {"s": sid, "c": chave}).mappings().first()
        if ex["empresa_id"] != empresa_id:
            raise AsaasErro(409, "Chave de envio já usada em outra empresa.")
        if ex["situacao"] == "criada" and ex["cobranca_id"]:
            return {"cobranca": cobranca_dict(db, sid, ex["cobranca_id"]), "repetida": True}
        achada = _achar_por_referencia(cli, ref)
        if achada:
            return _concluir(db, sid, cli, empresa_id, chave, achada, uid, repetida=True)
        db.execute(text("UPDATE asaas_criacoes SET situacao = 'criando', erro = NULL WHERE sindicato_id = :s AND chave = :c"), {"s": sid, "c": chave})
        db.commit()
    corpo = {"customer": v["asaas_id"], "billingType": "BOLETO", "value": d["valor"], "dueDate": d["vencimento"],
             "description": d["descricao"], "externalReference": ref, **_bloco_extra(d)}
    n = d.get("parcelas")
    if n and n > 1:
        corpo["installmentCount"] = n
        if d.get("valor_e_total"):
            corpo.pop("value")
            corpo["totalValue"] = d["valor"]
        else:
            corpo.pop("value")
            corpo["installmentValue"] = d["valor"]
    try:
        p = cli.criar_cobranca(corpo)
    except AsaasIndisponivel:
        achada = _achar_por_referencia(cli, ref, tolerante=True)
        if achada:
            return _concluir(db, sid, cli, empresa_id, chave, achada, uid)
        db.execute(text("UPDATE asaas_criacoes SET situacao = 'falhou', erro = 'sem resposta do Asaas' WHERE sindicato_id = :s AND chave = :c"), {"s": sid, "c": chave})
        db.commit()
        raise
    except AsaasErro as e:
        db.execute(text("UPDATE asaas_criacoes SET situacao = 'falhou', erro = :e WHERE sindicato_id = :s AND chave = :c"), {"s": sid, "c": chave, "e": e.mensagem[:300]})
        db.commit()
        raise
    return _concluir(db, sid, cli, empresa_id, chave, p, uid)


def _achar_por_referencia(cli: AsaasClient, ref: str, tolerante: bool = False) -> dict | None:
    try:
        for pagina in cli.listar_cobrancas(externalReference=ref):
            for p in pagina:
                if p.get("externalReference") == ref:
                    return p
    except (AsaasErro, AsaasIndisponivel):
        if not tolerante:
            raise
    return None


def _concluir(db: Connection, sid: int, cli: AsaasClient, empresa_id: int, chave: str, p: dict, uid: int, repetida: bool = False) -> dict:
    pids = [p["id"]]
    upsert_cobranca(db, sid, p, "sistema", "CRIADA", uid, cli, empresa_id)
    if p.get("installment"):  # parcelado: traz todas as parcelas geradas
        try:
            for pagina in cli.cobrancas_do_parcelamento(p["installment"]):
                for x in pagina:
                    upsert_cobranca(db, sid, x, "sistema", "CRIADA", uid, cli, empresa_id)
                    pids.append(x["id"])
        except (AsaasErro, AsaasIndisponivel):
            log.warning("parcelas de %s serão trazidas na próxima sincronização", p["installment"])
    db.execute(text("UPDATE asaas_criacoes SET situacao = 'criada', cobranca_id = :p, erro = NULL WHERE sindicato_id = :s AND chave = :c"), {"p": p["id"], "c": chave, "s": sid})
    db.commit()
    return {"cobranca": cobranca_dict(db, sid, p["id"]), "repetida": repetida, "parcelas_criadas": len(set(pids)) if p.get("installment") else 1}


def _cobranca_row(db: Connection, sid: int, pid: str, empresa_id: int | None = None):
    q = "SELECT * FROM asaas_cobrancas WHERE sindicato_id = :s AND asaas_id = :i" + (" AND empresa_id = :e" if empresa_id is not None else "")  # nosec B608 (fragmentos fixos)
    row = db.execute(text(q), {"s": sid, "i": pid, "e": empresa_id}).mappings().first()
    if not row:
        raise AsaasErro(404, "Cobrança não encontrada.")
    return row


def cobranca_dict(db: Connection, sid: int, pid: str) -> dict:
    return _formatar(_cobranca_row(db, sid, pid))


def _formatar(r) -> dict:
    d = dict(r)
    d.pop("payload", None)
    for k in ("desconto", "juros", "multa"):
        d[k] = json.loads(d[k]) if d.get(k) else None
    d["removida"] = bool(d["removida"])
    d["grupo"] = grupo_status(d["status"], d["removida"])
    d["editavel"] = d["status"] in EDITAVEL and not d["removida"]
    return d


def editar_cobranca(db: Connection, sid: int, cli: AsaasClient, empresa_id: int, pid: str, d: dict, uid: int) -> dict:
    atual = _cobranca_row(db, sid, pid, empresa_id)
    if atual["removida"] or atual["status"] not in EDITAVEL:
        raise AsaasErro(409, "Só é possível editar cobrança aguardando pagamento ou vencida.")
    corpo = {"billingType": atual["forma"] if atual["forma"] != "UNDEFINED" else "BOLETO",
             "value": d.get("valor", atual["valor_centavos"] / 100), "dueDate": d.get("vencimento", atual["vencimento"]),
             "description": d.get("descricao", atual["descricao"]) or "", **_bloco_extra(d)}
    p = cli.atualizar_cobranca(pid, corpo)
    upsert_cobranca(db, sid, p, "sistema", "EDITADA", uid, cli, empresa_id)
    db.commit()
    return cobranca_dict(db, sid, pid)


def excluir_cobranca(db: Connection, sid: int, cli: AsaasClient, empresa_id: int, pid: str, uid: int) -> dict:
    atual = _cobranca_row(db, sid, pid, empresa_id)
    if atual["removida"]:
        raise AsaasErro(409, "Esta cobrança já foi cancelada.")
    cli.excluir_cobranca(pid)  # regras do Asaas (ex.: cobrança paga não pode ser excluída) voltam como erro
    p = {**json.loads(atual["payload"]), "deleted": True}
    upsert_cobranca(db, sid, p, "sistema", "REMOVIDA", uid, cli, empresa_id)
    db.commit()
    return cobranca_dict(db, sid, pid)


def restaurar_cobranca(db: Connection, sid: int, cli: AsaasClient, empresa_id: int, pid: str, uid: int) -> dict:
    atual = _cobranca_row(db, sid, pid, empresa_id)
    if not atual["removida"]:
        raise AsaasErro(409, "Esta cobrança não está cancelada.")
    p = cli.restaurar_cobranca(pid)
    p["deleted"] = bool(p.get("deleted", False))
    upsert_cobranca(db, sid, p, "sistema", "RESTAURADA", uid, cli, empresa_id)
    db.commit()
    return cobranca_dict(db, sid, pid)


def atualizar_status(db: Connection, sid: int, cli: AsaasClient, empresa_id: int, pid: str, uid: int | None) -> dict:
    _cobranca_row(db, sid, pid, empresa_id)
    p = cli.obter_cobranca(pid)
    upsert_cobranca(db, sid, p, "sincronizacao", None, uid, cli, empresa_id)
    db.commit()
    return cobranca_dict(db, sid, pid)


# ───────── consultas ─────────
def resumo_financeiro(db: Connection, sid: int, empresa_id: int) -> dict:
    out = {g: {"valor_centavos": 0, "quantidade": 0} for g in ("pendente", "vencida", "paga", "estornada")}
    out["canceladas"] = 0
    for r in db.execute(text("SELECT status, removida, valor_centavos FROM asaas_cobrancas WHERE sindicato_id = :s AND empresa_id = :e"), {"s": sid, "e": empresa_id}).mappings():
        g = grupo_status(r["status"], bool(r["removida"]))
        if g == "cancelada":
            out["canceladas"] += 1
        else:
            out[g]["valor_centavos"] += r["valor_centavos"]
            out[g]["quantidade"] += 1
    return out


def listar_cobrancas(db: Connection, sid: int, empresa_id: int) -> list[dict]:
    rows = db.execute(text("SELECT * FROM asaas_cobrancas WHERE sindicato_id = :s AND empresa_id = :e ORDER BY vencimento DESC, asaas_id DESC"), {"s": sid, "e": empresa_id}).mappings().all()
    return [_formatar(r) for r in rows]


def listar_parcelamentos(db: Connection, sid: int, empresa_id: int) -> list[dict]:
    rows = db.execute(text(
        "SELECT p.asaas_id, p.parcelas, p.valor_parcela_centavos, p.valor_total_centavos, p.descricao, p.forma, "
        "(SELECT count(*) FROM asaas_cobrancas c WHERE c.sindicato_id = p.sindicato_id AND c.parcelamento_id = p.asaas_id) AS geradas "
        "FROM asaas_parcelamentos p WHERE p.sindicato_id = :s AND p.empresa_id = :e ORDER BY p.created_at DESC"), {"s": sid, "e": empresa_id}).mappings().all()
    return [dict(r) for r in rows]


def historico(db: Connection, sid: int, empresa_id: int, limite: int = 200) -> list[dict]:
    rows = db.execute(text(
        "SELECT h.*, u.username AS usuario, c.descricao FROM asaas_cobranca_historico h LEFT JOIN users u ON u.id = h.usuario_id "
        "LEFT JOIN asaas_cobrancas c ON c.sindicato_id = h.sindicato_id AND c.asaas_id = h.cobranca_id "
        "WHERE h.sindicato_id = :s AND h.empresa_id = :e ORDER BY h.id DESC LIMIT :l"),
        {"s": sid, "e": empresa_id, "l": limite}).mappings().all()
    return [dict(r) for r in rows]


# ═════════════════════════ WEBHOOK ═════════════════════════
def registrar_evento(db: Connection, sid: int, corpo: dict) -> tuple[int | None, str]:
    """Grava o evento recebido. Devolve (id_interno, 'novo'|'duplicado'). O mesmo evento (id) nunca é gravado/processado duas vezes."""
    eid = str(corpo.get("id") or "")[:100]
    evento = str(corpo.get("event") or "")[:60]
    if not eid or not evento:
        raise ValueError("Evento sem id ou sem tipo.")
    pagamento = corpo.get("payment") if isinstance(corpo.get("payment"), dict) else {}
    try:
        iid = db.execute(text(
            "INSERT INTO asaas_eventos (sindicato_id, evento_id, evento, pagamento_id, payload) VALUES (:s, :i, :e, :p, :pl) RETURNING id"),
            {"s": sid, "i": eid, "e": evento, "p": _t(pagamento.get("id"), 64), "pl": json.dumps(corpo, ensure_ascii=False, default=str)[:60000]}).scalar_one()
    except IntegrityError:
        db.rollback()
        return None, "duplicado"
    db.commit()
    return iid, "novo"


def processar_evento(db: Connection, sid: int, iid: int, cli: AsaasClient | None) -> str:
    """Aplica um evento já gravado. Atualiza a cobrança; se o cliente ainda não existe localmente, busca-o no Asaas."""
    ev = db.execute(text("SELECT id, evento, payload, tentativas FROM asaas_eventos WHERE id = :i AND sindicato_id = :s"), {"i": iid, "s": sid}).mappings().first()
    corpo = json.loads(ev["payload"])
    p = corpo.get("payment")
    situacao, erro, emp = "processado", None, None
    try:
        if ev["evento"] not in EVENTOS_PAGAMENTO or not isinstance(p, dict) or not p.get("id"):
            situacao = "ignorado"
        else:
            if ev["evento"] == "PAYMENT_DELETED":
                p = {**p, "deleted": True}
            elif ev["evento"] == "PAYMENT_RESTORED":
                p = {**p, "deleted": False}
            row = db.execute(text("SELECT empresa_id FROM asaas_clientes WHERE sindicato_id = :s AND asaas_id = :a"), {"s": sid, "a": p.get("customer")}).first()
            if not row and cli and p.get("customer"):
                c = cli.obter_cliente(p["customer"])  # cliente criado fora do sistema: importa na hora
                r = novo_resumo()
                upsert_cliente(db, sid, c, None, r)
                if r.pop("_endereco", False):
                    _acordar_automaticos()
                row = db.execute(text("SELECT empresa_id FROM asaas_clientes WHERE sindicato_id = :s AND asaas_id = :a"), {"s": sid, "a": p.get("customer")}).first()
                if not row:
                    situacao, erro = "ignorado", "cliente não importável (CPF, CNPJ inválido ou duplicado)"
            if row:
                emp = row[0]
                if not (p.get("status")):
                    p = {**p, "status": "PENDING"}
                upsert_cobranca(db, sid, p, "webhook", ev["evento"], None, cli, emp)
            elif situacao == "processado":
                situacao, erro = "erro", "cliente ainda não sincronizado e API indisponível"
    except (AsaasErro, AsaasIndisponivel) as e:
        db.rollback()
        situacao, erro = "erro", str(e)[:300]
    except Exception as e:  # nosec B110 - o evento fica salvo com o erro; nunca perder nem travar a fila do Asaas
        db.rollback()
        log.exception("falha ao processar evento %s", ev["id"])
        situacao, erro = "erro", f"{type(e).__name__}"
    db.execute(text("UPDATE asaas_eventos SET situacao = :s, erro = :e, empresa_id = :emp, tentativas = tentativas + 1, processado_em = :n WHERE id = :i AND sindicato_id = :sid"),
               {"s": situacao, "e": erro, "emp": emp, "n": agora(), "i": iid, "sid": sid})
    db.commit()
    return situacao


def reprocessar_eventos_com_erro(db: Connection, sid: int, cli: AsaasClient | None, limite: int = 100) -> int:
    n = 0
    for (iid,) in db.execute(text("SELECT id FROM asaas_eventos WHERE sindicato_id = :s AND situacao = 'erro' AND tentativas < 5 ORDER BY id LIMIT :l"), {"s": sid, "l": limite}).all():
        if processar_evento(db, sid, iid, cli) == "processado":
            n += 1
    return n


# ═════════════════════════ SINCRONIZAÇÃO (execução) ═════════════════════════
_travas: dict[int, threading.Lock] = {}  # uma trava POR sindicato: sincronizações de sindicatos diferentes não se bloqueiam
_travas_mestra = threading.Lock()


def _trava(sid: int) -> threading.Lock:
    with _travas_mestra:
        return _travas.setdefault(sid, threading.Lock())


def sincronizacao_em_andamento(sid: int) -> bool:
    return _trava(sid).locked()


def falha(db: Connection, sid: int, operacao: str, e: Exception) -> None:
    """Registra erro de comunicação (sem chave e sem dados pessoais)."""
    try:
        db.rollback()
        db.execute(text("INSERT INTO asaas_falhas (sindicato_id, operacao, status_http, mensagem) VALUES (:sid, :o, :s, :m)"),
                   {"sid": sid, "o": operacao[:60], "s": getattr(e, "status", None), "m": str(e)[:300]})
        db.commit()
    except Exception:  # nosec B110
        pass


def executar_sincronizacao(engine, sid: int, cli: AsaasClient, tipo: str = "completa", origem: str = "manual", uid: int | None = None) -> int | None:
    """Roda a sincronização inteira DE UM SINDICATO (uma por vez em cada sindicato). Devolve o id do registro em
    asaas_sincronizacoes (None se já havia uma rodando nesse sindicato)."""
    trava = _trava(sid)
    if not trava.acquire(blocking=False):
        return None
    try:
        with engine.connect() as db:
            rid = db.execute(text("INSERT INTO asaas_sincronizacoes (sindicato_id, tipo, origem, situacao, usuario_id) VALUES (:s, :t, :o, 'rodando', :u) RETURNING id"),
                             {"s": sid, "t": tipo, "o": origem, "u": uid}).scalar_one()
            db.commit()
            resumo, erro, situacao = {}, None, "ok"
            try:
                if tipo in ("completa", "clientes"):
                    resumo["clientes"] = sync_clientes(db, sid, cli, uid)
                if tipo in ("completa", "cobrancas"):
                    resumo["cobrancas"] = sync_cobrancas(db, sid, cli, None, uid)
                if tipo == "completa":
                    resumo["eventos_reprocessados"] = reprocessar_eventos_com_erro(db, sid, cli)
            except (AsaasErro, AsaasIndisponivel) as e:
                situacao, erro = ("parcial" if resumo else "erro"), str(e)[:300]
                falha(db, sid, f"sync_{tipo}", e)
            except Exception as e:  # nosec B110 - registra e encerra a rodada; nunca derruba o servidor
                log.exception("falha inesperada na sincronização com o Asaas")
                situacao, erro = "erro", type(e).__name__
                db.rollback()
            db.execute(text("UPDATE asaas_sincronizacoes SET situacao = :s, resumo = :r, erro = :e, finalizado_em = :n WHERE id = :i AND sindicato_id = :sid"),
                       {"s": situacao, "r": json.dumps(resumo, ensure_ascii=False), "e": erro, "n": agora(), "i": rid, "sid": sid})
            db.commit()
            return rid
    finally:
        trava.release()


def vencimento_valido(v: str) -> bool:
    try:
        return date.fromisoformat(v) >= date.today()
    except ValueError:
        return False
