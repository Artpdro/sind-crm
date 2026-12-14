"""Grava na empresa a situação cadastral e o porte da Receita Federal.

Usado pela verificação automática (fila em segundo plano: toda empresa cadastrada ou importada entra como 'pendente')
e pelo botão "Verificar agora" do perfil.

Porte do sistema: os portes são os mesmos da Receita (MEI, ME, EPP e Demais). Se a empresa ainda NÃO tem porte escolhido,
ele é preenchido pela Receita (optante pelo MEI → "MEI"). Porte escolhido manualmente nunca é sobrescrito."""
from sqlalchemy import Connection, text

from app import timeutil
from app.modules.receita.client import CnpjNaoEncontrado, ConsultaReceita, ReceitaIndisponivel, Situacao

MAX_TENTATIVAS = 5
PORTE_SISTEMA = {"Microempresa": "ME", "Empresa de Pequeno Porte": "EPP", "Demais": "Demais"}

_LIMPAR = ("receita_classificacao = NULL, receita_situacao = NULL, receita_data_situacao = NULL, receita_motivo = NULL, "
           "receita_porte = NULL, receita_mei = NULL, receita_razao_social = NULL, receita_fonte = NULL")


def porte_do_sistema(porte_receita: str | None, mei: bool | None) -> str | None:
    """Porte da Receita → nome do porte no sistema: MEI, ME, EPP ou Demais."""
    if mei:
        return "MEI"
    return PORTE_SISTEMA.get(porte_receita or "")


def _porte_id(db: Connection, sid: int, porte_receita: str | None, mei: bool | None = None) -> int | None:
    nome = porte_do_sistema(porte_receita, mei)
    r = db.execute(text("SELECT id FROM portes WHERE nome = :n AND ativa = 1 AND sindicato_id = :sid"), {"n": nome, "sid": sid}).first() if nome else None  # NOCASE
    return r[0] if r else None


def gravar_ok(db: Connection, sid: int, empresa_id: int, cnpj: str, s: Situacao) -> None:
    n = db.execute(text(
        "UPDATE empresas SET receita_status = 'ok', receita_classificacao = :cl, receita_situacao = :si, "
        "receita_data_situacao = :dt, receita_motivo = :mo, receita_porte = :po, receita_mei = :mei, "
        "receita_razao_social = :rs, receita_fonte = :fo, receita_consultado_em = :now, receita_tentativas = 0, receita_erro = NULL "
        "WHERE id = :i AND sindicato_id = :sid AND cnpj = :c"),  # cnpj = :c: se o CNPJ mudou durante a consulta, o resultado é descartado
        {"cl": s.classificacao, "si": s.situacao[:40], "dt": s.data_situacao, "mo": (s.motivo_situacao or "")[:300] or None,
         "po": s.porte, "mei": None if s.mei is None else int(s.mei), "rs": (s.razao_social or "")[:300] or None,
         "fo": s.fonte[:40], "now": timeutil.now(), "i": empresa_id, "c": cnpj, "sid": sid}).rowcount
    pid = _porte_id(db, sid, s.porte, s.mei) if n else None
    if pid:
        db.execute(text("UPDATE empresas SET porte_id = :p WHERE id = :i AND sindicato_id = :sid AND porte_id IS NULL"),
                   {"p": pid, "i": empresa_id, "sid": sid})


def gravar_nao_encontrado(db: Connection, sid: int, empresa_id: int, cnpj: str) -> None:
    db.execute(text(f"UPDATE empresas SET receita_status = 'nao_encontrado', {_LIMPAR}, receita_consultado_em = :now, "  # nosec B608
                    "receita_tentativas = 0, receita_erro = NULL WHERE id = :i AND sindicato_id = :sid AND cnpj = :c"),
               {"now": timeutil.now(), "i": empresa_id, "c": cnpj, "sid": sid})


def gravar_falha(db: Connection, sid: int, empresa_id: int, cnpj: str, erro: str) -> None:
    """Serviço fora/limite de uso: tenta de novo mais tarde; depois de MAX_TENTATIVAS vira 'erro' (botão refaz)."""
    db.execute(text(
        "UPDATE empresas SET receita_tentativas = receita_tentativas + 1, receita_erro = :e, "
        "receita_status = CASE WHEN receita_tentativas + 1 >= :m THEN 'erro' ELSE receita_status END "
        "WHERE id = :i AND sindicato_id = :sid AND cnpj = :c"), {"e": erro[:200], "m": MAX_TENTATIVAS, "i": empresa_id, "c": cnpj, "sid": sid})


def verificar(db: Connection, sid: int, consulta: ConsultaReceita, empresa_id: int, cnpj: str | None, usar_cache: bool = True) -> str:
    """Consulta e grava. Retorna 'ok' | 'nao_encontrado' | 'sem_cnpj' | 'indisponivel'. Não faz commit."""
    if not cnpj:
        db.execute(text("UPDATE empresas SET receita_status = 'sem_cnpj' WHERE id = :i AND sindicato_id = :sid AND cnpj IS NULL"), {"i": empresa_id, "sid": sid})
        return "sem_cnpj"
    try:
        s = consulta.consultar(cnpj, usar_cache=usar_cache)
    except CnpjNaoEncontrado:
        gravar_nao_encontrado(db, sid, empresa_id, cnpj)
        return "nao_encontrado"
    except ReceitaIndisponivel as e:
        gravar_falha(db, sid, empresa_id, cnpj, str(e) or "serviço indisponível")
        return "indisponivel"
    gravar_ok(db, sid, empresa_id, cnpj, s)
    return "ok"


def pendentes(db: Connection, limite: int) -> list[tuple[int, int, str | None]]:
    """Fila da thread automática: varre TODOS os sindicatos (global legítima) e devolve (id, sindicato_id, cnpj);
    cada gravação seguinte é feita por id + sindicato da própria linha, sem misturar dados."""
    return [(r[0], r[1], r[2]) for r in db.execute(text(
        "SELECT id, sindicato_id, cnpj FROM empresas WHERE receita_status = 'pendente' AND deleted_at IS NULL ORDER BY id LIMIT :l"),
        {"l": limite}).all()]


def resumo(db: Connection, sid: int) -> dict:
    por_status = dict(db.execute(text(
        "SELECT receita_status, count(*) FROM empresas WHERE deleted_at IS NULL AND sindicato_id = :sid GROUP BY receita_status"), {"sid": sid}).all())
    por_cls = dict(db.execute(text(
        "SELECT receita_classificacao, count(*) FROM empresas WHERE deleted_at IS NULL AND sindicato_id = :sid AND receita_status = 'ok' "
        "GROUP BY receita_classificacao"), {"sid": sid}).all())
    return {"status": por_status, "classificacao": por_cls}
