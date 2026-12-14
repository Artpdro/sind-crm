# Segurança — modelo de ameaças, controles e operação

Sistema: gestão e mapa de empresas do Sindnorte (FastAPI + SQLite + React). Este documento diz **o que está protegido, por qual mecanismo, qual teste prova, e o que ficou de fora**. Última revisão: preparação para produção (dezembro/2026).

## 0. Sindicatos (multi-tenant) e perfis

O sistema atende **vários sindicatos no mesmo servidor, com isolamento total**: cada sindicato tem as próprias empresas, grupos, situações/portes/tipos, campos personalizados, interações, anexos, importações, mapa, dashboard, relatórios, exportações, auditoria e **conta própria do Asaas**. O mesmo CNPJ pode existir em sindicatos diferentes (a unicidade é por sindicato).

**Regras que não têm exceção (todas com teste):**
- O `sindicato_id` **nunca vem do cliente**: sai da sessão. Enviá-lo no corpo é recusado (422) e na query é ignorado.
- **Falha fechada**: usuário sem sindicato, ou de sindicato inativo, não recebe nada; desativar um sindicato derruba as sessões na hora e impede novo login.
- Objeto de outro sindicato responde **404** (nunca 403, para não revelar que existe).
- Defesa em profundidade no banco: chaves compostas e gatilhos recusam vínculo entre registros de sindicatos diferentes, mesmo que uma rota futura tenha bug.
- `tests/test_isolamento_multitenant.py` percorre **todas as rotas**: cada uma precisa estar classificada (ESCOPADA / GLOBAL_SUPER / PUBLICA) e a classificação é conferida contra o que a rota realmente exige; rota nova sem classificação **faz o teste falhar**. Depois um admin do sindicato A chama cada rota escopada com ids do B: nada de B aparece, a resposta é 404 e o banco de B não muda um byte.

**Chaves do Asaas:** uma por sindicato, no banco, **cifradas com AES-256-GCM** (chave derivada de `APP_SECRET_KEY` por HKDF; nonce aleatório; o contexto da cifra inclui sindicato e finalidade, então um valor copiado de uma linha para outra não abre). A API devolve só os 4 últimos caracteres; chave e token do webhook nunca vão para resposta, log ou auditoria. A chave é conferida no Asaas **antes** de ser gravada. Webhook por conta: `/api/asaas/webhook/<código-da-conta>` com token próprio; código errado, token errado ou conta inativa dão a **mesma** resposta 404.

Três perfis. A regra vive em `backend/app/security/permissions.py` e `security/tenant.py`; o servidor confere **a cada requisição, lendo o perfil e o sindicato no banco**.

| Capacidade | Usuário Comum (`comum`) | Administrador (`admin`) | Superadmin (`superadmin`) |
|---|---|---|---|
| Ver dados do **seu** sindicato; exportar lista/resumo (Excel/PDF) | sim | sim | sim (do sindicato ativo) |
| **Registrar** visita/observação (tipo “outro”) e anexar foto/arquivo à própria interação | **sim** | sim | sim |
| Mudar a **situação** da empresa (pela interação) | **não (403)** | sim | sim |
| Cadastrar/editar/excluir empresas; remover anexos; importar; boletos | **não (403)** | sim | sim |
| Sincronizar o Asaas e registrar o aviso imediato **da conta do seu sindicato** | **não (403)** | sim | sim |
| Ver/cadastrar/trocar a **chave** do Asaas | **não** | **não** | sim |
| Usuários do **seu** sindicato (nunca superadmin) | **não** | sim | todos |
| Criar/editar/desativar sindicatos; escolher o sindicato ativo | **não** | **não** | sim |

O superadmin não pertence a nenhum sindicato: trabalha em **um sindicato ativo por vez** (seletor no topo; trocar recarrega a tela inteira). Sem sindicato ativo, as rotas de dados respondem 409 “Selecione um sindicato para continuar.”.

Garantias (todas com teste automatizado):
- O bloqueio é **no servidor**: esconder botão na tela é só conforto; chamar a API direto também retorna 403.
- `test_permissoes_matriz.py` **percorre todas as rotas da aplicação**: sem login → 401; Usuário Comum → 403 em toda rota que altera dados ou é só de administrador; rotas só do superadmin devolvem 403 ao administrador de sindicato; ao superadmin, nunca. Rota nova sem permissão declarada reprova o teste.
- Ninguém altera o próprio perfil, sindicato ou situação nem se exclui; o **último superadmin ativo** não pode ser rebaixado, bloqueado ou excluído; mudar perfil, sindicato ou bloquear encerra as sessões da pessoa; perfil desconhecido não tem nenhum acesso.
- Contas com histórico não são apagadas (só bloqueadas), para preservar a auditoria. Criação, mudança de perfil, bloqueio, redefinição de senha, exclusão, exportações e acessos negados ficam no registro de auditoria.
- Senhas: Argon2id, política mínima (12+ caracteres, maiúscula, minúscula, número, símbolo), troca obrigatória após criação/redefinição por outra pessoa, bloqueio por tentativas, limite de taxa por IP.
- Exportações (Excel/PDF): limite de taxa, auditadas; no Excel todo texto entra como texto literal (sem risco de fórmula injetada).

## 1. O que protegemos
| Ativo | Por quê importa |
|---|---|
| Cadastro de empresas (CNPJ, e-mails, telefones, endereços, observações) | dados pessoais possíveis (MEI/empresário individual) → LGPD |
| Histórico de interações e auditoria | prova de atendimento; deve ser imutável |
| Contas e sessões (senhas, tokens) | porta de entrada para tudo |
| Arquivo do banco, backups, PDFs gerados | cópia completa dos dados fora do sistema |
| Disponibilidade da importação/geocodificação | uso interno; falha não pode corromper dados |

## 2. Quem atacaria (e como) — modelo de ameaças (STRIDE resumido)
| Ameaça | Cenário | Controle no código | Prova (teste) |
|---|---|---|---|
| **S**poofing | adivinhar/forçar senha; roubar sessão | Argon2id; bloqueio 5 falhas/15 min; resposta igual p/ usuário inexistente (anti-enumeração); cookie HttpOnly `__Host-` + SameSite; token só como hash SHA-256; expira em 30 min ocioso / 8 h; rotação | `test_auth.py` |
| **T**ampering | CSRF; mass assignment; editar histórico/auditoria; dois operadores sobrescrevendo | token CSRF + checagem de Origin; modelos `extra="forbid"`; triggers que bloqueiam UPDATE/DELETE em histórico e auditoria; bloqueio otimista (`version`) | `test_auth`, `test_db_integrity`, `test_concorrencia_e_regressao` |
| **R**epudiation | "não fui eu que alterei" | auditoria imutável (quem, quando, IP, ação; guarda *quais campos* mudaram, não os valores) | `test_db_integrity` |
| **I**nformation disclosure | SQL injection; XSS; vazamento em erro; cache de dados pessoais; PDF/CSV com fórmula | consultas 100% parametrizadas (filtros montados por fragmentos fixos); React escapa; popup do mapa usa `textContent`; erros 500 genéricos; validação 422 sem refletir o valor; **`Cache-Control: no-store` em toda `/api`**; texto no PDF é escapado; células de planilha com `=`/`+`/`-`/`@` são neutralizadas | `test_concorrencia_e_regressao` (payloads SQL/HTML), `test_importacao`, `test_relatorios` |
| **D**enial of service | planilha-bomba; upload gigante; geração de PDF em loop; martelar login | limite 5 MB / 20 mil linhas; validação de zip (razão de compressão, macros, entidades XML); corpo limitado antes de ler; 30 PDFs/h por usuário; limites em login/importação/geocodificação; mapa limita marcadores; PDF limita empresas e atividades | `test_importacao`, `test_relatorios`, `test_mapa` |
| **E**levation of privilege | operador/visualizador chamando ação de admin; trocar `id` na URL | RBAC no servidor em cada rota (admin/operador/visualizador); autor sempre = usuário da sessão; empresa excluída some de lista, mapa, PDF e painel | `test_rbac_users`, `test_concorrencia_e_regressao` |
| **SSRF** | fazer o servidor acessar rede interna via geocodificador/mapa | destino **fixo** vindo do `.env`; só https; bloqueia localhost, IP privado, link-local, metadados (169.254.169.254); **sem seguir redirecionamentos**; resposta limitada; blocos de mapa só PNG 256×256 ≤ 300 KB; cache sem sair da pasta | `test_geocoding`, `test_pdf_mapa_ruas` |
| Upload malicioso | .xlsx com macro, link externo, caminho `../` | só `.xlsx`; processado em memória (nunca no disco); rejeita macro, externalLinks, criptografia, DOCTYPE/ENTITY | `test_importacao` |
| Corrida / integridade | duas confirmações da mesma importação; dois geocodificadores; mesmo CNPJ cadastrado juntos | `BEGIN IMMEDIATE`; vencedor único na confirmação; trava (`geocode_lease`); `UNIQUE` de CNPJ **no banco**; `version` | `test_importacao`, `test_empresas`, `test_concorrencia_e_regressao` |

## 3. Mapa de confiança (onde os dados cruzam fronteiras)
- **Navegador ⇄ API**: cookie de sessão + CSRF. Tudo é validado de novo no servidor.
- **Servidor → OpenStreetMap (Nominatim e blocos de mapa)**: sai **endereço de empresa** (consulta) e **coordenadas** (blocos). Não sai CNPJ, nome, e-mail nem telefone. Com o CNEFE importado, a maioria das empresas **nem consulta** a internet.
- **IBGE (CNEFE)**: só entrada de dados, importada pelo administrador via terminal (`scripts.cnefe`), nunca por upload no site.
- **Disco**: `data/sindnorte.db` (todos os dados), `data/cnefe.db` (público), `data/tiles` (público), `backups/` (dados pessoais).

## 4. LGPD (o que o sistema faz e o que cabe à organização)
- Minimização: auditoria não guarda valores antigos/novos de dados pessoais; popup do mapa não mostra e-mail/telefone; o diagnóstico de localização é restrito a administrador e operador (visualizador não vê).
- Exclusão lógica + histórico imutável: se for preciso apagar de fato um titular, é uma operação administrativa fora do uso normal (anonimizar os campos; o histórico mantém o vínculo por id). **Defina o procedimento com o jurídico.**
- **Cabe à organização**: base legal e finalidade, aviso aos titulares, prazo de retenção, quem pode ter conta, guarda dos backups e dos PDFs (cada PDF traz o aviso "uso interno").

## 5. Riscos que continuam (decisões conscientes)
| Risco | Situação | O que fazer |
|---|---|---|
| Sem HTTPS na máquina local | `http://localhost` é aceitável só no próprio computador | em rede/servidor: proxy HTTPS (Caddy/Nginx), `COOKIE_SECURE=true`, `APP_ENV=production` (o sistema recusa subir sem isso) |
| Sem autenticação em dois fatores | senha forte + bloqueio, mas sem 2FA | recomendado antes de expor na internet |
| Backups e banco sem criptografia própria | o SQLite é um arquivo comum | criptografia de disco (BitLocker/LUKS); backup em local controlado |
| Um único servidor / SQLite, vários sindicatos no mesmo arquivo | o isolamento é lógico (coluna `sindicato_id` + testes + gatilhos), não físico; sem alta disponibilidade | `docs/postgres-producao/` é só **referência histórica e está DESATUALIZADO** (anterior ao multi-sindicato); se for migrar para PostgreSQL, parta do esquema v12 e considere *row-level security* |
| `APP_SECRET_KEY` | quem tiver o `.env` **e** o banco lê as chaves do Asaas; se a chave for perdida, as chaves guardadas ficam ilegíveis | guarde cópia separada dos backups, permissão 600 no `.env`; para trocar, cadastre as chaves de novo pela tela Sindicatos |
| Geração de PDF pode segurar um processo por até ~25 s (download de blocos) | limitada por usuário (30/h) e cache de blocos | em muitos usuários simultâneos, aumente workers ou desligue `PDF_MAPA_RUAS` |
| Precisão da localização depende do CNEFE/OSM | endereços novos ou mal escritos caem em "estimada"/"revisão" | revisão humana + correção manual (já prevista) |
| **DAST não executado** | o ambiente onde o código foi escrito não tinha o alvo rodando para um scanner | rode o roteiro da seção 7 antes de expor o sistema |

## 6. Verificações automáticas (CI: `.github/workflows/ci.yml`)
`pytest` (527 testes na última execução) · `bandit` (SAST) · `pip-audit` e `npm audit` (dependências; ambos sem vulnerabilidades conhecidas em 21/10/2026) · `gitleaks` (segredos no histórico) · build do frontend · job manual **ZAP baseline** (DAST) descrito abaixo.

## 7. Roteiro de DAST (OWASP ZAP baseline) — fazer antes de publicar
1. Suba o sistema num ambiente de teste (nunca contra produção) com dados fictícios.
2. `docker run --rm -t --network host -v "$PWD:/zap/wrk" ghcr.io/zaproxy/zaproxy:stable zap-baseline.py -t http://localhost:5173 -r zap.html` (ou use o job **dast** do GitHub Actions, que sobe o sistema e roda o baseline).
3. Faça uma segunda passada **autenticada** (ZAP → Contexts/Users) para alcançar as telas e rotas que exigem login.
4. Para cada alerta: corrigir **+ teste de regressão + registrar aqui**. Alertas esperados e aceitáveis: ausência de `Strict-Transport-Security` em `http://localhost` (só vale com HTTPS); cabeçalhos do servidor de desenvolvimento do Vite (o build de produção deve ser servido por Nginx/Caddy com CSP própria — ver seção 8).

## 8. Checklist para colocar em produção
- [ ] `APP_ENV=production`, `COOKIE_SECURE=true`, `ALLOWED_ORIGINS` só com o domínio real, `TRUST_PROXY_HEADERS=true` **apenas** atrás de proxy confiável
- [ ] HTTPS válido; frontend servido do build (`npm run build`) com CSP: `default-src 'self'; img-src 'self' data: https://tile.openstreetmap.org; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'`
- [ ] `.env` fora do git, permissão só do dono; senhas de admin fortes e únicas; SMTP configurado se quiser "esqueci minha senha"
- [ ] `GEOCODER_EMAIL` real (política do OSM)
- [ ] Backup agendado: `python -m scripts.backup --manter 14` (Agendador de Tarefas do Windows ou cron), cópia fora da máquina, **teste de restauração** feito uma vez
- [ ] Disco criptografado; atualizações do sistema operacional em dia
- [ ] DAST (seção 7) sem alertas médios/altos abertos
- [ ] Rotina de atualização de dependências (`pip-audit`, `npm audit`) a cada release

## 9. Registro de achados desta revisão
| # | Achado | Gravidade | Correção | Teste |
|---|---|---|---|---|
| 1 | Respostas de `/api/dashboard` e `/api/relatorios/*` saíam **sem `Cache-Control: no-store`** (a lista de rotas protegidas era manual e esqueceu as novas) | média | regra invertida: **toda** `/api/*` recebe `no-store` (rota nova já nasce protegida) | `test_cabecalhos_de_seguranca_nos_novos_endpoints` |
| 2 | `vite` 8.3.x com 3 avisos "high" (`launch-editor`, só no servidor de desenvolvimento no Windows) | alta (dev) | `npm audit fix` → 0 vulnerabilidades | CI `npm audit` |
| 3 | Sem rotina de backup | média | `scripts/backup.py` (cópia consistente com sistema ligado, verificação de integridade, retenção) | `test_backup_*` |
| 4 | Concorrência de edição, trava do geocodificador, interações e PDFs simultâneos sem prova automatizada | baixa | testes com threads | `test_concorrencia_e_regressao` |

### Achados da revisão de produção (dezembro/2026)
| # | Achado | Gravidade | Situação |
|---|---|---|---|
| 5 | **Repositório público continha o banco real** (`backend/data/sindnorte.db`: empresas e 2 contas com hash de senha), além de `.venv` e `node_modules` versionados | **alta** | Nesta versão os três deixaram de ser versionados e entraram no `.gitignore`. **Continuam no histórico do git, na `main` e nas branches antigas.** Ação do dono: tornar o repositório **privado**, **trocar as senhas** das contas `arthur` e `teste2`, e (opcional) apagar o histórico. |
| 6 | E-mail pessoal em `.env.example` | baixa | removido |
| 7 | Perfis `operador`/`visualizador` com permissões espalhadas pelos arquivos | média | perfis unificados em `comum`/`admin` com RBAC central e teste de matriz |
| 8 | `react-router` com avisos de segurança (partes de SSR que o sistema não usa) | baixa | `npm audit fix` |
| 9 | Produção insegura por engano (cookie sem `Secure`, origens `*`) | média | com `APP_ENV=production` o sistema **se recusa a iniciar** nessas condições |
