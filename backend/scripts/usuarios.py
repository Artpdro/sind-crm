"""Menu passo a passo para gerenciar usuários (aberto pelo USUARIOS.bat).
  python -m scripts.usuarios            → menu
  python -m scripts.usuarios primeiro   → só cria o primeiro administrador (usado pelo INICIAR.bat)"""
import getpass
import sys

from scripts.admin import PERFIS, ErroUsuario, ativar, criar_usuario, imprimir_lista, redefinir_senha, tem_admin_ativo, validar_usuario

REGRA_SENHA = "A senha precisa ter pelo menos 10 caracteres, com letras e números ou símbolos, e não pode conter o nome de usuário."


def _perguntar(msg: str, obrigatorio: bool = True) -> str:
    while True:
        v = input(msg).strip()
        if v or not obrigatorio:
            return v
        print("  Campo obrigatório.")


def _sim(msg: str, padrao: bool = True) -> bool:
    v = input(msg + (" [S/n] " if padrao else " [s/N] ")).strip().lower()
    return padrao if not v else v in ("s", "sim", "y")


def _senha(usuario: str) -> str:
    print("  " + REGRA_SENHA + " (a senha não aparece enquanto você digita)")
    while True:
        s1 = getpass.getpass("  Senha: ")
        s2 = getpass.getpass("  Repita a senha: ")
        if s1 != s2:
            print("  As senhas não conferem. Tente de novo.")
            continue
        from app.security.passwords import validate_password_policy
        err = validate_password_policy(s1, usuario)
        if err:
            print("  " + err)
            continue
        return s1


def _usuario() -> str:
    while True:
        try:
            return validar_usuario(_perguntar("  Nome de usuário (para o login): "))
        except ErroUsuario as e:
            print("  " + str(e))


def criar(perfil: str | None = None) -> None:
    print()
    u = _usuario()
    nome = _perguntar("  Nome completo (opcional): ", obrigatorio=False)
    email = _perguntar("  E-mail (opcional, usado para recuperar a senha): ", obrigatorio=False)
    if not perfil:
        print("  Perfis: 1) Superadministrador (todos os sindicatos)  2) Administrador (acesso total a UM sindicato)\n"
              "          3) Usuário Comum (só consulta, filtros, exportações e relatórios de UM sindicato)")
        while True:
            op = _perguntar("  Perfil [1/2/3]: ")
            if op in ("1", "2", "3"):
                perfil = PERFIS[int(op) - 1]
                break
            print("  Escolha 1, 2 ou 3.")
    sindicato = None
    if perfil != "superadmin":
        sindicato = _perguntar("  Sindicato (identificador, ex.: sindinorte): ").lower()
    trocar = perfil != "superadmin" and _sim("  Exigir que o usuário troque a senha no primeiro acesso?")
    senha = _senha(u)
    try:
        criar_usuario(u, senha, perfil, email, nome, trocar_senha=trocar, sindicato=sindicato)
        print(f"\n  Usuário '{u}' criado com perfil {perfil}" + (f" no sindicato {sindicato}." if sindicato else "."))
    except ErroUsuario as e:
        print("\n  Não foi possível criar: " + str(e))


def redefinir() -> None:
    print()
    u = _perguntar("  Usuário que terá a senha redefinida: ")
    senha = _senha(u)
    try:
        redefinir_senha(u, senha)
        print("\n  Senha redefinida. O usuário vai precisar trocá-la no próximo login (e foi desconectado).")
    except ErroUsuario as e:
        print("\n  " + str(e))


def ativar_desativar(ativo: bool) -> None:
    print()
    u = _perguntar(f"  Usuário a {'reativar' if ativo else 'desativar'}: ")
    try:
        ativar(u, ativo)
        print("\n  Feito." + ("" if ativo else " O usuário não consegue mais entrar e foi desconectado."))
    except ErroUsuario as e:
        print("\n  " + str(e))


def primeiro_admin() -> None:
    if tem_admin_ativo():
        return
    print("=" * 70)
    print("  PRIMEIRO ACESSO: crie o SUPERADMINISTRADOR do sistema (ele cadastra os sindicatos).")
    print("=" * 70)
    while not tem_admin_ativo():
        criar("superadmin")


def menu() -> None:
    opcoes = {"1": ("Listar usuários", imprimir_lista), "2": ("Criar usuário", criar), "3": ("Redefinir senha", redefinir),
              "4": ("Desativar usuário", lambda: ativar_desativar(False)), "5": ("Reativar usuário", lambda: ativar_desativar(True))}
    while True:
        print("\n" + "=" * 50 + "\n  USUÁRIOS DO SISTEMA TAVARES DE MELO\n" + "=" * 50)
        for k, (t, _) in opcoes.items():
            print(f"  {k}) {t}")
        print("  0) Sair")
        op = input("\nEscolha: ").strip()
        if op == "0" or op.lower() == "sair":
            return
        if op in opcoes:
            print()
            opcoes[op][1]()
        else:
            print("Opção inválida.")


def main() -> None:
    try:
        primeiro_admin() if sys.argv[1:] == ["primeiro"] else menu()
    except (KeyboardInterrupt, EOFError):
        print("\nCancelado.")


if __name__ == "__main__":
    main()
