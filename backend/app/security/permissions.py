"""Controle de acesso por funções (RBAC) — ÚNICO lugar onde se decide quem pode o quê.

O sistema administra UM único sindicato e tem três níveis de usuário:
  superadmin – acesso completo: tudo o que o administrador faz, mais as configurações gerais (conta do Asaas), a gestão de
               administradores e de usuários comuns e a definição do perfil (permissões) de cada um.
  admin      – gestão operacional do sindicato: cadastro e edição de empresas, grupos, cobranças, importação, integrações e
               usuários COMUNS. Não gerencia administradores nem superadministradores e não vê as configurações gerais.
  comum      – Usuário Comum: consulta, exporta e REGISTRA visitas/observações (com foto ou arquivo opcional). Não altera
               cadastro, situação, grupos, boletos, não exclui nada e não acessa área administrativa.

As rotas não comparam papéis diretamente: declaram a permissão de que precisam
(`Depends(exigir(Perm.ESCREVER))`) e este módulo decide. A checagem acontece sempre no servidor,
com o papel lido do banco a cada requisição (mudança de perfil vale na hora).
"""
from enum import StrEnum

from fastapi import Depends, HTTPException

from app.security import sessions


class Perm(StrEnum):
    VER = "ver"                    # dashboard, empresas, financeiro, boletos, mapa, filtros
    EXPORTAR = "exportar"          # listas e resumos em Excel/PDF, relatórios
    REGISTRAR = "registrar"        # só ACRESCENTAR: nova interação (visita/observação) e anexar foto/arquivo a ela
    ESCREVER = "escrever"          # cadastrar/editar/excluir empresas, grupos, boletos, localização, situação
    ADMINISTRAR = "administrar"    # usuários comuns, integrações, importação, auditoria
    CONFIGURAR = "configurar"      # só superadmin: configurações gerais (conta do Asaas), administradores e perfis de acesso


PERFIS = ("superadmin", "admin", "comum")
ROTULO = {"superadmin": "Superadministrador", "admin": "Administrador", "comum": "Usuário Comum"}

_CONCEDIDAS: dict[str, frozenset[Perm]] = {
    "superadmin": frozenset(Perm),
    "admin": frozenset(Perm) - {Perm.CONFIGURAR},
    "comum": frozenset({Perm.VER, Perm.EXPORTAR, Perm.REGISTRAR}),
}

# Perfis que cada perfil pode CRIAR, editar, redefinir a senha e excluir (a hierarquia de gestão de usuários).
_GERENCIA: dict[str, frozenset[str]] = {
    "superadmin": frozenset({"superadmin", "admin", "comum"}),
    "admin": frozenset({"comum"}),
}


def tem(role: str | None, perm: Perm) -> bool:
    """Papel desconhecido (ou ausente) não tem nenhuma permissão."""
    return perm in _CONCEDIDAS.get(role or "", frozenset())


def pode_gerenciar(role: str | None, perfil_alvo: str | None) -> bool:
    """O `role` pode gerenciar contas do perfil `perfil_alvo`? Superadmin: todos. Admin: só usuários comuns. Comum: nenhum."""
    return (perfil_alvo or "") in _GERENCIA.get(role or "", frozenset())


def exigir(perm: Perm):
    """Dependência FastAPI: exige login + a permissão informada (403 caso contrário)."""
    def dep(user: sessions.SessionUser = Depends(sessions.current_user)) -> sessions.SessionUser:
        if not tem(user.role, perm):
            raise HTTPException(status_code=403, detail="Sem permissão para esta operação.")
        return user
    return dep


pode_ver = exigir(Perm.VER)
pode_exportar = exigir(Perm.EXPORTAR)
pode_registrar = exigir(Perm.REGISTRAR)
pode_escrever = exigir(Perm.ESCREVER)
so_admin = exigir(Perm.ADMINISTRAR)
so_super = exigir(Perm.CONFIGURAR)
