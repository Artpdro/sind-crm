# Tavares de Melo Advogados Associados — Gestão de Empresas e Cobranças

Sistema web de gestão de empresas (cadastro, consulta por CNPJ, visitas e observações com foto, mapa, importação de planilhas, relatórios em PDF/Excel) com **cobranças pelo Asaas** e **Relatório de Débitos** por empresa. Atende **vários sindicatos** no mesmo servidor, cada um totalmente isolado dos demais.

- **Backend:** Python 3.12+ (FastAPI) com banco **SQLite** (um arquivo, sem servidor de banco).
- **Frontend:** React + Vite. As telas já vão compiladas em `frontend/dist` e são servidas pelo próprio backend (Node só é preciso para alterar as telas).
- **Perfis:** **Usuário Comum** consulta, exporta e registra visitas/observações (com foto ou arquivo opcional); **Administrador** (de um sindicato) também cadastra, edita e gerencia usuários; **Superadmin** gerencia os sindicatos e as contas do Asaas.

## Instalação do zero (Linux, Mac ou Windows com terminal)

Precisa de **Python 3.12 ou mais novo** e de internet na instalação. Nada de dados, senhas ou chaves vem no repositório: o banco é **criado vazio** pelo próprio sistema.

```bash
git clone https://github.com/Artpdro/sind-crm.git && cd sind-crm/backend
python -m venv .venv
# Linux/Mac: source .venv/bin/activate        Windows: .venv\Scripts\activate
pip install -r requirements.txt               # para rodar os testes: requirements-dev.txt
cp .env.example .env                          # Windows: copy .env.example .env
```
1. **Configuração (`backend/.env`)**: o `.env.example` já roda em desenvolvimento. Preencha `APP_SECRET_KEY` com `openssl rand -hex 32` (32+ caracteres; **obrigatório em produção**, é ele que cifra as chaves do Asaas) e, se quiser o mapa, `GEOCODER_EMAIL` com um e-mail seu. Para produção use `backend/.env.production.example` (HTTPS e `COOKIE_SECURE=true`). **O `.env` nunca vai para o Git.**
2. **Banco de dados:** `python -m scripts.init_db` cria `backend/data/sindnorte.db` com todas as tabelas e cadastros padrão (situações, portes, tipos). A API também faz isso ao iniciar e **nunca apaga dados**; um banco mais antigo é migrado sozinho, com cópia de segurança antes em `backups/`.
3. **Primeiro usuário:** `python -m scripts.admin create-superadmin SEU_USUARIO --email voce@exemplo.com.br` (a senha é pedida de forma oculta: mínimo 10 caracteres, com letra e número ou símbolo).
4. **Ligar:** `uvicorn app.main:app --port 8000` e abrir `http://localhost:8000`. Entre com o superadmin → menu **Sindicatos** → crie o sindicato → menu **Usuários** → crie o Administrador e os Usuários Comuns.
5. **Conferir:** `http://localhost:8000/api/health` deve responder `{"status":"ok"}`.

Para alterar as telas: `cd frontend && npm ci && npm run build` (o `dist` gerado precisa ser enviado junto), ou `npm run dev` e abrir `http://localhost:5173`.

**Fora do repositório de propósito** (veja o `.gitignore`): banco de dados (`backend/data/*`), `.env`, backups, logs, caches, `node_modules`, `.venv` e as bases de endereços do IBGE (CNEFE, `.zip` de cada município: baixe no site do IBGE e importe como descrito em *Mapa e geocodificação*).

**Hospedagem em servidor (VPS):** passo a passo em `docs/IMPLANTACAO-HOSTINGER.md`. No Windows, sem terminal, use o `INICIAR.bat` (seção abaixo).

## Versão para uso local no Windows (sem VS Code, sem Node)

Precisa só do **Python 3.12 ou mais novo**: baixe em https://www.python.org/downloads/windows/ e, no instalador, **marque "Add python.exe to PATH"**. Depois, na pasta do sistema:

| Arquivo | Para que serve |
|---|---|
| **`INICIAR.bat`** | Liga o sistema e abre o navegador em `http://localhost:8000`. Na **primeira vez** prepara tudo sozinho (leva alguns minutos e precisa de internet) e, se o banco não tiver administrador, pede para criar um. **Para desligar, feche a janela preta.** |
| **`USUARIOS.bat`** | Menu para **listar, criar** (Administrador ou Usuário Comum), **redefinir senha, desativar e reativar** usuários. Funciona com o sistema ligado ou desligado. |
| **`BACKUP.bat`** | Cópia de segurança do banco em `backend\backups` (mantém as 14 mais recentes). Guarde uma cópia fora do computador. |

- As telas já vão compiladas em `frontend/dist` e são entregues pelo próprio servidor. **Se alterar o código do frontend**, gere de novo com `npm run build` na pasta `frontend` (precisa de Node só nesse caso) e envie o `dist` junto.
- A configuração fica em `backend\.env`, criado na primeira execução (não vai para o git). Opções úteis: `PORTA=8000` (troque se a porta estiver ocupada), `ACESSO_REDE=true` (outros computadores da mesma rede acessam pelo IP mostrado na janela; libere a porta no Firewall do Windows se pedido), `ABRIR_NAVEGADOR=false`, `GEOCODER_EMAIL=seu@email` (recomendado para o mapa).
- O ambiente Python do sistema fica em `backend\.venv-win` (criado sozinho; apague a pasta para reinstalar do zero). Os dados ficam em `backend\data\sindnorte.db`.
- Também dá para usar os scripts direto no terminal (com o ambiente ativado), por exemplo: `python -m scripts.admin create-user maria --perfil comum --sindicato SLUG`, `python -m scripts.admin list-users`, `python -m scripts.admin set-active maria nao`, `python -m scripts.admin reset-password maria`. A senha sempre é pedida de forma oculta (nunca vai na linha de comando).
- Em Linux/Mac o equivalente do `INICIAR.bat` é `python -m scripts.iniciar` (na pasta `backend`, com o ambiente ativado).

## Rodar em modo de desenvolvimento (precisa de Python 3.12+ e Node 20+)

**Backend** (terminal 1):
```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate        Linux/Mac: source .venv/bin/activate
pip install -r requirements-dev.txt          # (se atualizou de uma versão anterior, rode de novo)
cp .env.example .env                     # Windows: copy .env.example .env
python -m scripts.init_db                # cria/atualiza o banco (a API também faz isso ao iniciar; nunca apaga dados)
python -m scripts.admin create-superadmin SEU_USUARIO     # dono do sistema (vê todos os sindicatos); pede a senha (mín. 10 caracteres, letra + número/símbolo)
uvicorn app.main:app --port 8000
```
**Frontend** (terminal 2):
```bash
cd frontend
npm install
npm run dev                              # abra http://localhost:5173
```

## Testes e verificações
```bash
cd backend && pytest                     # suíte completa (cada teste usa um banco SQLite temporário; precisa de requirements-dev.txt)
bandit -q -r app scripts && pip-audit -r requirements.txt
cd ../frontend && npm audit
```

## Regras de dados já implementadas
- **ID interno** da empresa gerado pelo banco; **CNPJ normalizado (14 dígitos, texto) com UNIQUE no banco**. Empresas sem CNPJ são permitidas (a planilha tem 21); CNPJ com formato ou dígito verificador inválido é recusado.
- CNPJ, CEP e telefones são sempre **texto** (zeros à esquerda preservados). O **número do endereço é texto livre** (10A, S/N, Loja 01...); a parte numérica é guardada à parte para o futuro filtro par/ímpar.
- Empresa excluída some das telas (**exclusão lógica**); o histórico de interações nunca é apagado nem editado (nem pelo banco).
- Mudar o endereço marca a localização como desatualizada **sem apagar as coordenadas anteriores**.
- Edição com **bloqueio otimista**: se outra pessoa alterou a empresa, o salvamento é recusado e você recarrega.
- A auditoria registra *quais campos* mudaram, não os valores (minimização de dados, LGPD).
- **Duplicatas na importação (Fase 3):** quando o mesmo CNPJ aparecer em mais de uma linha, será mantido o registro mais completo.

## Importação do Excel (só Administrador) — menu "Importar"
1. **Enviar** a planilha (.xlsx ou .xls): o sistema valida e mostra a **prévia** (nada é gravado ainda): novas, para atualizar, sem alteração, duplicadas, rejeitadas e quais entrarão para revisão.
2. **Escolher o modo** e **confirmar**. É tudo-ou-nada: se algo falhar, nenhuma empresa é alterada. Cada importação só pode ser confirmada uma vez.
- **Identificação por CNPJ** (normalizado). Mesmo CNPJ em mais de uma linha: **fica a linha mais completa** (empate: a primeira).
- **Linhas sem CNPJ ou com CNPJ inválido/incompleto**: entram como **empresas novas marcadas "Revisar"**; o valor original do CNPJ fica guardado (`cnpj_original`) e nada é inventado. O mesmo vale para CEP incompleto, telefone/email inválidos (o valor original vai para o motivo) e endereço sem rua ou sem cidade. Reimportar o mesmo arquivo não duplica essas linhas (comparação por nome + rua + número + cidade).
- **Atualizar** só troca valores que vieram preenchidos e diferentes; célula vazia **nunca apaga** dado existente; situação, campos personalizados, informações adicionais e coordenadas não são tocados. Coluna opcional **Porte** (MEI, ME, EPP ou Demais) corrige o porte; coluna opcional **Grupo** (vários separados por vírgula) inclui a empresa nos grupos, criando os que não existem; a importação nunca tira a empresa de um grupo. Email antigo substituído vai para os emails adicionais. Mudou o endereço: a localização é marcada como desatualizada (coordenadas preservadas).
- "Cidade - Estado" (ex.: "Olinda - Pernambuco") é separado em cidade e UF. Textos que começam com `= + - @` ganham um apóstrofo (**neutralização de fórmulas**, para futuras exportações).
- **Outros modelos**: também é aceita a planilha com os cabeçalhos *Nome* (= Nome da Empresa), *Empresa* (= Nome Fantasia) e *CPF ou CNPJ* (= CNPJ); colunas a mais (ex.: Identificador externo, Valor vencido) são ignoradas. CPF no lugar do CNPJ entra para revisão; CNPJ gravado como número sem os zeros à esquerda é corrigido quando o dígito verificador confere.
- **Segurança do upload**: `.xlsx` ou `.xls` (formato detectado pelo conteúdo; o `.xls` é lido com `xlrd`, só valores); limite de 5 MB e 20.000 linhas; o arquivo **não é gravado em disco**, é lido em memória; recusa macros, objetos incorporados, vínculos externos, ZIP com caminhos perigosos, zip bomb, planilha com senha e qualquer declaração XML (`DOCTYPE`/`ENTITY`); fórmulas nunca são calculadas; até 10 envios por hora.
- **LGPD**: as linhas da planilha ficam guardadas só enquanto a prévia está aberta (apagadas ao confirmar, cancelar ou depois de 24 h). A auditoria registra a operação e as contagens, nunca dados das empresas.

## Mapa e geocodificação (Fase 4)
**Regra de ouro: o mapa só lê coordenadas já gravadas no banco. Abrir o mapa nunca consulta serviço externo** (testado).
- **Automática**: ao iniciar a API, uma tarefa em segundo plano mapeia as empresas na fila (`pendente`) a 1 consulta/s e dorme quando não há nada. Cadastro, edição de endereço, importação e "pedir nova geocodificação" a acordam na hora. Se o servidor for reiniciado, retoma de onde parou. Desligue com `GEOCODER_AUTO=false`.
- Para as ~3.900 empresas importadas: de ~30 min a ~2 h com o servidor ligado (depende de quantas buscas o OpenStreetMap responde; o sistema aprende sozinho a pular a busca "com número" quando ela quase nunca acha) (ou use `python -m scripts.geocode`, que pode pausar/continuar; só um geocodificador roda por vez). **Teste a qualidade antes**: `python -m scripts.geocode --amostra 15 --dry-run` mostra o que seria encontrado sem gravar nada.
- **Quem recebe os endereços**: o serviço público Nominatim (OpenStreetMap) — envie o seu contato em `GEOCODER_EMAIL`. Política de uso: máx. 1 consulta/s, User-Agent identificado, sem uso abusivo; sem garantia de disponibilidade. Alternativas: Nominatim próprio (`GEOCODER_URL` + `GEOCODER_ALLOW_LOCAL=true`) ou serviço pago (Google/Mapbox, exigiria trocar o cliente). Mapa de fundo: tiles do OpenStreetMap (uso interno leve é permitido; para muito acesso, use outro provedor).
- Estados: **Localizado** (achado na cidade certa, com o número **ou pela rua** — o OSM quase nunca tem o número no Brasil; pontos "aproximados" aparecem menores no mapa) · **Para revisão** (só pelo CEP/bairro, em rodovia/estrada, ou em cidade diferente da cadastrada) · **Não encontrado** · **Pendente**.
- **Localização EXATA por número (recomendado)**: o OpenStreetMap quase não tem número de casa no Brasil; o **CNEFE do IBGE (Censo 2022)** tem rua, número e coordenada. Baixe o `.zip` de cada município no site do IBGE (Geociências → Downloads → *Cadastro Nacional de Endereços para Fins Estatísticos* → Censo Demográfico 2022 → Pernambuco → arquivo do município, ex.: Paulista 2610707, Olinda 2609600, Igarassu 2606804, Abreu e Lima 2600054, Ilha de Itamaracá 2607604, Itapissuma 2607752), e rode na pasta `backend`: `python -m scripts.cnefe importar caminho\2610707_PAULISTA.zip` (pode passar vários; se o município não for reconhecido use `--nome "Cidade"`), depois `python -m scripts.cnefe aplicar` para refazer as localizações (manuais são mantidas). A base fica em `data/cnefe.db` (não vai para o git) e funciona **sem internet**. Ordem de busca: CNEFE número exato (*endereço exato*) → número vizinho do mesmo lado da rua (*estimada entre vizinhos*, marcada como aproximada, com os números usados na observação) → ponto médio da rua → só se a rua não existir no CNEFE, OpenStreetMap. Limites honestos: o CNEFE é cadastro de endereços do censo (nem toda empresa nova tem ponto); nomes muito diferentes entre planilha e IBGE caem no OpenStreetMap; confira o resultado com `python -m scripts.geocode --diagnostico` (mostra quantas ficaram por fonte e precisão) e corrija manualmente os casos duvidosos. `python -m scripts.cnefe status` lista o que foi importado.
- **Se o mapa não estiver mapeando**: menu **Localização** → painel de **Diagnóstico** (motivos agrupados, último erro do serviço, exemplos), botão **Testar conexão** e **Devolver à fila** (refaz as não encontradas / para revisão com a busca atual). No terminal: `python -m scripts.geocode --testar` (1 consulta: mostra se o serviço responde ou bloqueia), `--diagnostico` (sem internet) e `--amostra 15 --dry-run --detalhe` (mostra cada busca tentada). Os campos de endereço são limpos antes da busca (lixo depois da vírgula, "1ª Travessa", "Rodovia BR-101 Norte", "Ilha de Itamaracá"→"Itamaracá"); quando o campo "rua" traz só o nome do município (≈ 5% da planilha), isso **não é buscado como rua**: usa CEP/bairro ou explica o motivo. A empresa continua cadastrada em qualquer caso. Se o endereço mudar, o marcador antigo **fica no mapa** até uma nova localização válida substituí-lo. Correção manual (latitude/longitude) no perfil.
- Pesquisa: **rua** = "contém" (sem acentos/maiúsculas); **bairro** e **cidade** = igualdade exata; **número** "100" também acha 100A, 100-B e 100/102; pares/ímpares usam o número-base, e **S/N, Fundos etc. ficam de fora** (o mapa informa quantas). Lista, contador e mapa usam os mesmos filtros.
- Segurança: o endereço de empresas só vai como parâmetro codificado da consulta; destino fixo e validado (bloqueia localhost/redes internas/metadados, não segue redirecionamentos); popup do mapa montado sem HTML (anti-XSS).

## Consulta de situação cadastral na Receita Federal (aba Consultar)
- Ao pesquisar um CNPJ, o sistema mostra a **situação cadastral na Receita Federal** — **ATIVA**, **INAPTA** ou **INATIVA** (baixada, suspensa ou nula; a situação oficial também aparece) — com razão social, data e motivo da situação, município e data de abertura; e, logo abaixo, se a empresa está cadastrada no sistema (com atalho para cadastrar já preenchendo nome e nome fantasia).
- O site oficial da Receita exige captcha e não tem API pública gratuita; a consulta usa espelhos públicos dos **dados abertos do CNPJ** da Receita, nesta ordem: BrasilAPI → ReceitaWS → CNPJ.ws (se um falhar ou estiver no limite, tenta o próximo). Os dados abertos são atualizados pela Receita periodicamente, então uma mudança muito recente pode demorar a aparecer.
- **Verificação automática (cadastro e importação)**: toda empresa cadastrada, importada pela planilha ou com CNPJ alterado entra numa fila e tem a **situação cadastral e o porte** consultados sozinhos, em segundo plano (não trava o cadastro nem a importação). O resultado aparece na lista de empresas (coluna *Receita*) e no perfil (card *Receita Federal*, com botão **Verificar agora**). As empresas que já estavam no banco também entram na fila na primeira vez que o sistema sobe com esta versão (~5.000: cerca de 2 h com o servidor ligado, se os serviços permitirem).
- **Porte**: a Receita classifica em Microempresa, Empresa de Pequeno Porte ou Demais (e informa se é MEI). Os portes do sistema são os mesmos: **MEI, ME, EPP e Demais**. Se a empresa ainda **não tem porte** no sistema, ele é preenchido pela Receita (optante pelo MEI → *MEI*). **Porte escolhido manualmente nunca é sobrescrito.** Ao atualizar para esta versão, os portes antigos viram: Microempresa → ME, Pequena → EPP, Média/Grande → Demais.
- Ritmo: 1 consulta a cada `RECEITA_INTERVALO` segundos (padrão 1,5); se todos os serviços estiverem fora ou no limite, espera 5 min e continua de onde parou. Depois de 5 falhas seguidas a empresa fica como *Falha na consulta* (o botão *Verificar agora* refaz). Desligue só a parte automática com `RECEITA_AUTO=false`.
- Precisa de internet. Limite de 20 consultas por minuto por usuário; a mesma consulta fica 10 min em cache (botão **Consultar novamente** ignora o cache). Desligue com `RECEITA_CONSULTA=false`; ordem dos serviços em `RECEITA_PROVEDORES`.
- Segurança: destinos fixos (só https, bloqueia rede interna, não segue redirecionamentos), CNPJ validado (dígito verificador) antes de sair, resposta com tamanho limitado; nada é gravado no banco.

## Integração com o Asaas (API v3) — clientes, boletos e pagamentos

O Asaas é a **fonte** dos clientes e do financeiro; o banco local guarda uma cópia sincronizada (consultas rápidas) mais o que só o sistema tem (grupos, interações, anexos, mapa).

**Primeiros passos (sempre no Sandbox):**
1. Crie uma conta de testes em **sandbox.asaas.com** → *Integrações → Chaves de API* → gere a chave.
2. Entre como **superadmin** → menu **Sindicatos** → *Asaas e opções* do sindicato → ambiente **Teste**, cole a chave e **Salvar**. A chave é conferida, guardada **cifrada** (precisa de `APP_SECRET_KEY` no `.env`) e nunca mais aparece. Cada sindicato tem a sua conta.
3. Reinicie o sistema (`INICIAR.bat`). Na primeira vez com este código, o banco é copiado sozinho para a pasta `backups\` (`pre-migracao-v10-...db`) **antes** de ser migrado.
4. Menu **Asaas** (só administrador) → *Sincronizar tudo agora*: importa **todos** os clientes (paginando de 100 em 100) e as cobranças. Empresas são casadas por **CNPJ** (nada é duplicado). Clientes com CPF, sem documento, com CNPJ inválido ou repetido ficam listados como ignorados.
5. Abra uma empresa → aba **Financeiro**: indicadores (pendente / vencido / recebido), histórico de cobranças e de alterações, **Nova cobrança** (valor, descrição, vencimento, desconto, juros, multa, parcelamento), **Ver boleto / Baixar** (PDF), **Linha digitável** (com botão de copiar) e **código de barras**, **Fatura** (link do Asaas), **Atualizar**, **Editar** e **Cancelar/Restaurar** (cancelar é só do administrador). Parcelado gera o **carnê em PDF**.
6. Só troque o ambiente para **Valendo** (com a chave de produção) depois de validar tudo no Sandbox.

**Regras:**
- Cadastro: valor **não vazio** do Asaas vence o local; campo vazio no Asaas nunca apaga o dado local. Editar uma empresa vinculada atualiza o **Asaas primeiro** (se ele recusar, nada é salvo). O CNPJ de empresa vinculada não é alterado aqui.
- As ~milhares de empresas locais **não** são criadas em massa no Asaas: use *Enviar ao Asaas* na aba Financeiro de cada empresa (procura o CNPJ lá antes; só cria se não existir).
- Boleto duplicado é evitado por chave de envio (duplo clique, repetição, falha de rede: o sistema confere no Asaas pela referência antes de tentar de novo).
- Valores ficam em centavos. Erros de comunicação ficam registrados (menu Asaas, sem a chave).

**Atualização automática dos pagamentos:**
- **Webhook** (um endereço por conta: `POST /api/asaas/webhook/<código-da-conta>`, criado pelo botão *Ativar aviso imediato*; o antigo `/api/asaas/webhook` só atende a primeira conta e existe por compatibilidade): trata PAYMENT_CREATED/UPDATED/CONFIRMED/RECEIVED/OVERDUE/DELETED/RESTORED/REFUNDED/PARTIALLY_REFUNDED. Autenticado por token (`ASAAS_WEBHOOK_TOKEN`, 32+ caracteres, e `ASAAS_WEBHOOK_EMAIL`); cada evento é gravado antes de ser processado e o mesmo evento nunca é processado duas vezes. O Asaas só entrega em endereço **público na internet**: num computador local use um túnel (ex.: Cloudflare Tunnel) ou hospedagem, e cadastre o endereço no menu Asaas.
- **Conferência automática** (`ASAAS_SYNC_AUTO_MINUTOS`, padrão 30): baixa clientes e cobranças pela API e reprocessa eventos com erro. Mantém tudo atualizado mesmo **sem** webhook.

**Testes:** os testes automáticos usam um Asaas simulado (`backend/tests/asaas_fake.py`); o teste com a chave Sandbox real deve ser feito na sua máquina.

## Relatório de Débitos (aba "Débitos" na área de cada empresa)
- Mostra todas as cobranças da empresa: **descrição, valor, vencimento, data do pagamento (quando pago) e situação** (*Pago*, *Em aberto* ou *Vencido*), ordenadas pelo vencimento (mais antigas ou mais novas primeiro).
- **Resumo:** total de débitos (tudo o que foi cobrado), total pago, **saldo pendente** (em aberto + vencido) e quantidade de vencidos. Os totais acompanham os filtros.
- **Filtros:** por situação e por período de vencimento (de/até). **Exportar PDF** e **Exportar Excel** levam exatamente o que está na tela, com os mesmos filtros.
- **Regra de "vencido":** cobrança vencida no Asaas, ou ainda não paga com vencimento anterior a hoje (horário de Recife). Pagamento atrasado continua *Pago*. Cobranças **canceladas** e **estornadas** ficam fora dos valores (as estornadas são só contadas num aviso).
- **Fonte dos dados:** as cobranças já sincronizadas do Asaas (`asaas_cobrancas`); o relatório só lê, não cria tabela nem lançamento, então não há duplicidade. Cada parcela é uma cobrança própria. Empresa sem cobranças mostra a mensagem "ainda não tem cobranças registradas".
- **Quem usa:** qualquer perfil vê e exporta (o Usuário Comum também). Cada sindicato só enxerga as próprias empresas; exportações são registradas na auditoria e limitadas por hora.

## Segurança e operação (Fase 6)
Leia **`docs/SEGURANCA.md`**: modelo de ameaças, mapa de controles com os testes que os provam, riscos que continuam, roteiro de DAST e checklist de produção. Backup: `python -m scripts.backup --manter 14` (funciona com o sistema ligado; restaurar = parar o servidor e copiar o arquivo por cima de `data/sindnorte.db`).

## Relatórios em PDF e painel (Fase 5)
- **Mapa → Baixar PDF**: gera o PDF com **exatamente** as empresas da busca atual (mesmos filtros da lista e do mapa, inclusive rua, número, par/ímpar, porte, tipo, grupo, situação e campos personalizados). Traz critérios, totais, mapa com as **ruas do OpenStreetMap** (imagem montada no servidor a partir dos blocos de mapa, com os pontos das empresas por cima, escala e crédito do OSM; os pontos são numerados como na lista quando há até 60) — sem internet ou se o serviço de mapas falhar, o PDF usa um mapa esquemático e avisa, dados de cada empresa, classificação da localização e a **última interação**. Com filtro de rua/número a lista sai ordenada por endereço (serve como relatório por rua ou número). Limite: 1500 empresas por PDF (`MAX_PDF_EMPRESAS`); acima disso o sistema pede para refinar a busca. Os blocos de mapa ficam em cache em `backend/data/tiles` por 14 dias (a política do OpenStreetMap pede cache e uso moderado: cada PDF usa no máximo ~30 blocos, e áreas muito grandes caem no mapa esquemático). Segurança do download: endereço fixo vindo do `.env` (`TILES_URL`, só https, bloqueia localhost/rede interna e redirecionamentos), só aceita PNG 256×256 de até 300 KB. Para desligar a imagem de ruas: `PDF_MAPA_RUAS=false`.
- **Relatórios → Atividades por data**: escolha período, tipo de atividade, responsável, situação e cidade; veja o resumo (por tipo, responsável e dia) e a lista na tela, e baixe o PDF. Baseia-se nas interações registradas nas empresas. As datas valem pelo **horário de Recife** (UTC-3). Período máximo de 366 dias; até 3000 atividades por PDF (`MAX_PDF_ATIVIDADES`).
- **Início**: painel com totais, empresas no mapa, cadastros para revisão, atividades dos últimos 30 dias, distribuição por situação/cidade/porte/grupo, cadastros e atividades recentes.
- **Grupos**: aba para criar, renomear e apagar grupos (apagar não apaga as empresas) e incluir/retirar empresas, uma a uma, selecionadas ou todas de uma busca (até 5.000 por vez). Na aba **Empresas** há filtro por grupo e por porte e a ordenação (Nome A–Z, Z–A, nome fantasia ou mais recentes). Em **Relatórios** dá para escolher quais tipos de interação entram.
- Segurança: login obrigatório; filtros validados e parametrizados; todo texto do banco é escapado antes de entrar no PDF (marcação não vira formatação); limite de 30 PDFs por hora por usuário; cada geração é auditada (quais filtros e quantas empresas, sem gravar os dados). O PDF contém dados pessoais: o rodapé avisa uso interno.

## Arquivo `.env`: comentários
Não escreva comentário **na mesma linha** de um valor vazio (`CHAVE=   # texto`): o leitor de `.env` entende o comentário como valor. O `.env.example` já vem com os comentários em linhas separadas e o sistema ignora valores que começam com `#`. `GEOCODER_EMAIL` precisa ser um e-mail válido ou ficar vazio.

## Backup
Com a API parada, copie `backend/data/sindnorte.db` (e, se existirem, os arquivos `-wal` e `-shm`).

## Limitações desta versão local
- **SQLite não tem PostGIS.** Latitude/longitude ficam em colunas numéricas com índice; a busca por área usa "caixa" (latitude/longitude mín. e máx.). "Empresas próximas" exata, em escala, volta com PostgreSQL na produção.
- **Sem usuários de banco com privilégios diferentes.** O histórico de interações e a auditoria são protegidos por *triggers* (nenhum UPDATE/DELETE, nem pela aplicação), mas quem tem acesso ao arquivo do banco pode alterá-lo: proteja a pasta `data/` e o computador.
- **Escritas são serializadas** (uma de cada vez). Para o uso local de poucos usuários isso não é problema.
- `numero_base` (parte numérica do número do endereço, usada no filtro par/ímpar) é calculada pela aplicação, não pelo banco.
- Não serve para hospedar na Vercel (o disco de lá é temporário). Para publicar, use um **VPS da Hostinger** (a Hostinger só roda Python em VPS): passo a passo em `docs/IMPLANTACAO-HOSTINGER.md`.

## Documentação de produção
- `docs/IMPLANTACAO-HOSTINGER.md`: instalação no VPS (Nginx, HTTPS, serviço, backup diário).
- `docs/BACKUP-E-RESTAURACAO.md`, `docs/DEPENDENCIAS.md`, `docs/PROMPTS-USUARIOS.md` (criar Usuário Comum e Administrador), `docs/RELATORIO-TESTES.md`, `docs/SEGURANCA.md` (perfis e permissões).
- Modelo de variáveis: `backend/.env.production.example`.
- **Ainda sem tela:** gerenciar campos personalizados (existe na API: `/api/campos`; documentação interativa em http://localhost:8000/api/docs com a API rodando). Usuários e sindicatos têm tela própria.
- **A qualidade real da geocodificação ainda não foi medida** (o ambiente de desenvolvimento não alcança o OpenStreetMap; os testes usam um serviço simulado). Rode a amostra com `--dry-run` e confira.
- Empresa **excluída** que reaparece na planilha pelo mesmo CNPJ é rejeitada (ainda não há tela para restaurar).
- Reset de senha por e-mail exige SMTP; sem ele, use `python -m scripts.admin reset-password USUARIO`.


## Vários sindicatos, perfis e segredo mestre

- **Sindicatos:** um servidor atende vários sindicatos com **isolamento total** (empresas, usuários, anexos, relatórios, auditoria e conta do Asaas separados). O mesmo CNPJ pode existir em mais de um. Detalhes e provas em `docs/SEGURANCA.md`.
- **Perfis:** `superadmin` (dono do sistema; gerencia sindicatos, chaves do Asaas e usuários de qualquer sindicato; trabalha em um sindicato por vez, pelo seletor no topo), `admin` (administra **um** sindicato; não vê a chave do Asaas) e `comum` (consulta, exporta e **registra visitas/observações** com foto opcional, sem alterar cadastro, situação, grupos nem boletos).
- **`APP_SECRET_KEY`** (`.env`, obrigatório em produção, 32+ caracteres): cifra as chaves do Asaas no banco. Mantenha fora do git e fora dos backups.
- **Atualizando um sistema que já existia:** ao subir esta versão o banco é migrado (backup automático `pre-migracao-v12-*`); tudo que já existia vai para o sindicato `SINDICATO_INICIAL_NOME` (padrão *Sindinorte*), os administradores antigos viram **superadmin** e os usuários comuns ficam nesse sindicato. Se a chave do Asaas estava no `.env`, rode `python -m scripts.migrar_asaas_env` uma vez.
- Aviso: `docs/postgres-producao/` está **desatualizado** (anterior ao multi-sindicato).
