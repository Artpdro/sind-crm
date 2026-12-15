# Prompts para criar usuários

Use cada prompt, **sem alterar**, com um assistente (por exemplo o Claude) que esteja com o repositório aberto no servidor, ou siga-o você mesmo como roteiro. **Nenhum prompt contém senha**: a senha é sempre digitada no terminal (que não a exibe) ou na tela **Usuários**, e a pessoa é obrigada a trocá-la no primeiro acesso.

---

## Prompt 1 — Criar **Usuário Comum** (consulta, exporta e registra visitas)

```
Preciso criar uma conta de USUÁRIO COMUM no sistema da Tavares de Melo Advogados Associados.

PERFIL: "Usuário Comum" (valor interno: comum). Acesso a consulta, exportação/relatórios e REGISTRO de visitas e observações (com foto ou arquivo opcional) nas empresas do sindicato. NÃO pode cadastrar/editar/excluir empresas, mudar situação, mexer em grupos, boletos ou usuários.
PODE: ver o dashboard e indicadores; consultar/pesquisar empresas e seus dados cadastrais; ver informações financeiras, boletos e status; usar filtros e pesquisas (inclusive Em débito / Em dia / Boletos a vencer); exportar a lista de empresas em Excel ou PDF; exportar o resumo individual da empresa em PDF; consultar relatórios.
NÃO PODE (e o servidor deve bloquear mesmo por chamada direta à API): cadastrar, editar ou excluir empresas; alterar campos cadastrais; modificar dados financeiros; criar, editar, cancelar ou excluir boletos; registrar interações ou anexos; sincronizar com o Asaas; alterar configurações/integrações; importar planilhas; gerenciar usuários ou permissões.

DADOS DA CONTA (pergunte-me o que faltar): nome de usuário (3 a 50 caracteres: letras, números, ponto, hífen ou sublinhado), nome completo, e-mail (opcional).

COMO CRIAR — use apenas o mecanismo seguro do sistema:
 a) Se eu estiver logado como Administrador do sindicato (ou Superadmin): tela "Usuários" → "Novo usuário" → Perfil "Usuário Comum".
 b) No servidor: cd /opt/sindnorte/app/backend && sudo -u sindnorte bash -c 'set -a; . ./.env; set +a; /opt/sindnorte/venv/bin/python -m scripts.admin create-user NOME_DE_USUARIO --perfil comum --sindicato SLUG_DO_SINDICATO --nome "NOME COMPLETO" [--email EMAIL]'
    (o comando pede a senha provisória no terminal; ela deve ter 12+ caracteres com maiúscula, minúscula, número e símbolo, e não conter o nome de usuário).

REGRAS: NUNCA escreva, grave em arquivo, em código, em variável de ambiente ou neste chat nenhuma senha; não use senha fixa nem padrão; não desative a troca de senha no primeiro acesso (não use --sem-troca).

VERIFICAÇÃO ao final: liste os usuários (python -m scripts.admin list-users) e confirme que a conta aparece com perfil comum, ativa; peça-me para entrar com ela e confirmar que NÃO vê "Cadastrar empresa", "Editar", "Usuários", "Asaas" nem "Cadastros", mas vê "Exportar planilha" e "Exportar resumo em PDF". Entregue-me a senha provisória por um canal seguro diferente deste chat.
```

---

## Prompt 2 — Criar **Administrador** (acesso total)

```
Preciso criar uma conta de ADMINISTRADOR no sistema da Tavares de Melo Advogados Associados.

PERFIL: "Administrador" (valor interno: admin). Acesso TOTAL, sem restrições.
PODE TUDO: ver, cadastrar, editar e excluir empresas; gerenciar dados cadastrais e grupos; consultar e gerenciar informações financeiras; usar a integração com o Asaas (sincronizar, enviar clientes, emitir, editar, cancelar e restaurar boletos, webhook); consultar históricos, auditoria e relatórios; exportar em PDF e Excel; importar planilhas; gerenciar usuários (criar, editar, bloquear, redefinir senha, excluir, definir o perfil de cada um); alterar configurações e cadastros auxiliares.
CUIDADO: este perfil pode apagar dados e mexer em cobranças reais. Crie somente para quem realmente precisa e registre para quem foi concedido.

DADOS DA CONTA (pergunte-me o que faltar): nome de usuário (3 a 50 caracteres: letras, números, ponto, hífen ou sublinhado), nome completo, e-mail (recomendado, para recuperação de senha).

COMO CRIAR — use apenas o mecanismo seguro do sistema:
 a) Se eu já for Administrador do sindicato (ou Superadmin) logado: tela "Usuários" → "Novo usuário" → Perfil "Administrador" (e, se eu for Superadmin, o Sindicato).
 b) No servidor: cd /opt/sindnorte/app/backend && sudo -u sindnorte bash -c 'set -a; . ./.env; set +a; /opt/sindnorte/venv/bin/python -m scripts.admin create-user NOME_DE_USUARIO --perfil admin --sindicato SLUG_DO_SINDICATO --email EMAIL'  (Administrador de UM sindicato; para o dono do sistema, que vê todos os sindicatos, use create-superadmin NOME_DE_USUARIO --email EMAIL)
    (primeiro acesso ou emergência; o comando pede a senha no terminal; mínimo 12 caracteres com maiúscula, minúscula, número e símbolo, sem o nome de usuário).

REGRAS: NUNCA escreva, grave ou transmita nenhuma senha neste chat, em arquivos, no código ou em variáveis de ambiente; sem senha padrão; mantenha a troca de senha obrigatória no primeiro acesso para contas criadas por outra pessoa.

VERIFICAÇÃO ao final: python -m scripts.admin list-users deve mostrar a conta com o perfil e o sindicato corretos, ativa; peça-me para entrar e confirmar que vê "Usuários" e "Asaas"; confirme que a ação ficou na auditoria (ação "usuario_criado"). Se houver mais de um administrador, lembre-me de revisar a lista periodicamente e bloquear contas que não forem mais necessárias.
```
