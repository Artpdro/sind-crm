"""Controle de acesso por funções (RBAC) — ÚNICO lugar onde se decide quem pode o quê.

Perfis:
  superadmin – sem sindicato: cadastra sindicatos, contas Asaas e usuários de qualquer sindicato; trabalha em UM sindicato
               ativo por vez (escolhido na sessão) e, dentro dele, faz tudo.
  admin      – Administrador de UM sindicato: acesso total dentro dele. Não vê chaves do Asaas nem outros sindicatos.
  comum      – Usuário Comum: consulta, exporta e REGISTRA visitas/observações (com foto ou arquivo opcional) nas empresas do seu
               sindicato. Não altera cadastro, situação, grupos, boletos nem exclui nada.

As rotas não comparam papéis diretamente: declaram a permissão de que precisam
(`Depends(exigir(Perm.ESCREVER))`) e este módulo decide. A checagem acontece sempre no servidor,
com o papel lido do banco a cada requisição (mudança de perfil vale na hora).
"""
from enum import StrEnum

from fastapi import Depends, HTTPException

from app.security import sessions, tenant


class Perm(StrEnum):
    VER = "ver"                    # dashboard, empresas, financeiro, boletos, mapa, filtros
    EXPORTAR = "exportar"          # listas e resumos em Excel/PDF, relatórios
    REGISTRAR = "registrar"        # só ACRESCENTAR: nova interação (visita/observação) e anexar foto/arquivo a ela
    ESCREVER = "escrever"          # cadastrar/editar/excluir empresas, grupos, boletos, localização, situação
    ADMINISTRAR = "administrar"    # dentro do sindicato: usuários, integrações, configurações, importação, auditoria
    GLOBAL = "global"              # só superadmin: sindicatos, contas Asaas, usuários de qualquer sindicato


PERFIS = ("superadmin", "admin", "comum")
ROTULO = {"superadmin": "Superadministrador", "admin": "Administrador", "comum": "Usuário Comum"}

_CONCEDIDAS: dict[str, frozenset[Perm]] = {
    "superadmin": frozenset(Perm),
    "admin": frozenset(Perm) - {Perm.GLOBAL},
    "comum": frozenset({Perm.VER, Perm.EXPORTAR, Perm.REGISTRAR}),
}


def tem(role: str | None, perm: Perm) -> bool:
    """Papel desconhecido (ou ausente) não tem nenhuma permissão."""
    return perm in _CONCEDIDAS.get(role or "", frozenset())


def exigir(perm: Perm):
    """Dependência FastAPI: exige login + a permissão informada (403 caso contrário)."""
    def dep(user: sessions.SessionUser = Depends(sessions.current_user)) -> sessions.SessionUser:
        if not tem(user.role, perm):
            raise HTTPException(status_code=403, detail="Sem permissão para esta operação.")
        return user
    return dep


pode_ver = exigir(Perm.VER)
pode_exportar = exigir(Perm.EXPORTAR)
pode_escrever = exigir(Perm.ESCREVER)
so_admin = exigir(Perm.ADMINISTRAR)


def exigir_ctx(perm: Perm):
    """Como `exigir`, mas devolve o contexto do sindicato (`Ctx`): para rotas de dados do CRM."""
    def dep(ctx: tenant.Ctx = Depends(tenant.tenant)) -> tenant.Ctx:
        if not tem(ctx.role, perm):
            raise HTTPException(status_code=403, detail="Sem permissão para esta operação.")
        return ctx
    return dep


ctx_ver = exigir_ctx(Perm.VER)
ctx_exportar = exigir_ctx(Perm.EXPORTAR)
ctx_registrar = exigir_ctx(Perm.REGISTRAR)
ctx_escrever = exigir_ctx(Perm.ESCREVER)
ctx_admin = exigir_ctx(Perm.ADMINISTRAR)
so_super = exigir(Perm.GLOBAL)
