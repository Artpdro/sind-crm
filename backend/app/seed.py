"""Cadastros-padrão que todo sindicato novo recebe (situações, portes e tipos de empresa).
Cada sindicato tem os seus próprios e pode editá-los em Cadastros."""
from sqlalchemy import text

SITUACOES = [("Ativa", "#15803d"), ("Inativa", "#6b7280"), ("Em acompanhamento", "#b45309"), ("Visitada", "#1d4ed8"),
             ("Contato realizado", "#0e7490"), ("Sem contato", "#b91c1c"), ("Pendente", "#a16207")]
PORTES = ["ME", "EPP", "MEI", "Demais"]
TIPOS = ["Matriz", "Filial", "MEI"]


def semear_cadastros(db, sindicato_id: int) -> None:
    """Idempotente: não duplica o que já existe (nome é único por sindicato)."""
    for ordem, (nome, cor) in enumerate(SITUACOES, start=1):
        db.execute(text("INSERT OR IGNORE INTO situacoes (sindicato_id, nome, cor, ordem) VALUES (:s, :n, :c, :o)"),
                   {"s": sindicato_id, "n": nome, "c": cor, "o": ordem})
    for nome in PORTES:
        db.execute(text("INSERT OR IGNORE INTO portes (sindicato_id, nome) VALUES (:s, :n)"), {"s": sindicato_id, "n": nome})
    for nome in TIPOS:
        db.execute(text("INSERT OR IGNORE INTO tipos_empresa (sindicato_id, nome) VALUES (:s, :n)"), {"s": sindicato_id, "n": nome})
