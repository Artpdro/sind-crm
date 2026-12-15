"""Coleta (somente leitura) dos dados exportados: usa os MESMOS filtros da tela (companies.filters.montar)."""
from sqlalchemy import Connection, text

from app.modules.asaas import situacao as fin
from app.modules.companies import service as csvc
from app.modules.companies.filters import Filtros, montar

MAX_LINHAS = 20000  # teto de segurança (a base tem ~4 mil empresas)


def empresas_filtradas(db: Connection, sid: int, f: Filtros, limite: int = MAX_LINHAS) -> tuple[list[dict], int]:
    w, p = montar(db, f, sid)
    total = db.execute(text("SELECT count(*) FROM empresas e WHERE " + w), p).scalar_one()  # nosec B608
    rows = db.execute(text(csvc.BASE_SELECT + "WHERE " + w + " ORDER BY unaccent(e.nome), e.id LIMIT :lim"), {**p, "lim": limite}).mappings().all()  # nosec B608
    itens = [csvc._base(r) for r in rows]
    ids = [i["id"] for i in itens]
    resumo: dict[int, dict] = {}
    for n in range(0, len(ids), 500):  # SQLite limita variáveis por consulta
        resumo.update(fin.resumo_por_empresa(db, sid, ids[n:n + 500]))
    for i in itens:
        i.update(resumo[i["id"]])
    return itens, total


def totais(itens: list[dict]) -> dict:
    t = {s: 0 for s in ("em_debito", "em_dia", "a_vencer", "sem_vinculo")}
    for i in itens:
        t[i["situacao_financeira"]] += 1
    t["valor_vencido_centavos"] = sum(i["fin_vencido_centavos"] for i in itens)
    t["valor_a_vencer_centavos"] = sum(i["fin_a_vencer_centavos"] for i in itens)
    return t
