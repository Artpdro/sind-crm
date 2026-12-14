"""Contexto de sindicato (tenant) de cada requisição.

O sindicato NUNCA vem do cliente (corpo, query, cabeçalho): vem da sessão. Usuário admin/comum trabalha no sindicato
em que foi cadastrado; o superadmin trabalha no sindicato ATIVO da sessão, que ele escolhe em POST /api/sessao/sindicato.
Toda rota de dados do CRM recebe um `Ctx` e filtra por `ctx.sindicato_id`; sem sindicato, nada é entregue (falha fechada)."""
from dataclasses import dataclass

from fastapi import Depends, HTTPException

from app.security import sessions


@dataclass(frozen=True)
class Ctx:
    user: sessions.SessionUser
    sindicato_id: int
    is_super: bool

    # atalhos: as rotas usam ctx.user_id / ctx.username como já faziam com o usuário
    @property
    def user_id(self) -> int:
        return self.user.user_id

    @property
    def username(self) -> str:
        return self.user.username

    @property
    def role(self) -> str:
        return self.user.role

    @property
    def sindicato_nome(self) -> str | None:
        return self.user.sindicato_nome


def tenant(user: sessions.SessionUser = Depends(sessions.current_user)) -> Ctx:
    """Exige sessão válida (senha já trocada) e um sindicato ativo. Superadmin sem sindicato escolhido recebe 409."""
    is_super = user.role == "superadmin"
    if user.sindicato_id is None:
        if is_super:
            raise HTTPException(status_code=409, detail="Selecione um sindicato para continuar.")
        raise HTTPException(status_code=403, detail="Sua conta não está vinculada a um sindicato ativo.")
    return Ctx(user=user, sindicato_id=user.sindicato_id, is_super=is_super)
