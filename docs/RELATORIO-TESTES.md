# Relatório de testes (dezembro/2026)

Tudo abaixo foi **executado de verdade** nesta versão. O que não foi possível testar está na seção 5, sem disfarce.

## 1. Resultado geral
| Verificação | Resultado |
|---|---|
| Suíte automatizada do backend (`pytest`) | **897 testes, 0 falhas** |
| Análise estática de segurança (`bandit -ll`) | 0 achados (código com SQL de montagem constante tem `# nosec` justificado) |
| Compilação do frontend (`tsc --noEmit` + `vite build`) | sem erros |
| Dependências do frontend (`npm audit`) | avisos do `react-router` corrigidos com `npm audit fix` |
| Ensaio de migração em **cópia** do banco real (v5 → v11) | 5.064 empresas, 2 usuários e 5 interações preservados; `integrity_check` ok; chaves estrangeiras ok; cópia `pre-migracao` criada; arquivo original intocado |

## 2. Funcional
- **Filtros financeiros** (`test_filtro_financeiro`, 9 cenários): Em débito, Em dia, Boletos a vencer e sem vínculo são **mutuamente exclusivos** (nenhuma empresa em duas categorias); vencido/aguardando/pago/cancelado/estornado tratados pelos status do Asaas; vencimento "hoje" conta como a vencer; combinam com busca, grupo e porte.
- **Pesquisa dinâmica**: no navegador, digitar atualiza a lista sem apertar botão (espera de 300 ms); os filtros viram parâmetros na requisição.
- **Exportações** (`test_exportacoes`): Excel e PDF respeitam os filtros ativos, trazem título, data e identificação do sistema; PDF da lista recusa mais de 3.000 empresas com mensagem clara; resumo da empresa (cadastro, situação financeira, boletos, movimentações, contatos) é somente leitura (comparação completa do banco antes/depois).
- **Usuários**: criar, mudar perfil, bloquear, redefinir senha e excluir (com as travas descritas na seção 3).

## 3. Segurança (ataques reais simulados)
- **Autorização**: `test_permissoes_matriz` percorre **todas** as rotas: sem login → 401; Usuário Comum → 403 em toda alteração e em toda rota de administrador; administrador nunca recebe 403.
- **Escalada de privilégio**: Usuário Comum não consegue mudar o próprio perfil, nem de outro, nem criar contas; último administrador ativo não pode ser rebaixado/bloqueado/excluído; mudança de perfil e bloqueio valem imediatamente.
- **Injeção de SQL**: cargas clássicas em busca, filtros e login; tabelas e dados permaneceram idênticos.
- **XSS**: texto malicioso salvo em campos aparece como texto (JSON + CSP `default-src 'none'` na API; literal no Excel; texto puro no PDF).
- **CSRF**: requisições de outra origem recusadas.
- **Senhas e segredos**: hashes Argon2id; nenhuma senha, hash ou chave em respostas da API nem no `frontend/dist`; leitura de arquivos fora da pasta estática bloqueada (path traversal).
- **Planilha Excel**: nenhuma célula vira fórmula.
- **Auditoria**: criação/alteração/exclusão de usuário, exportações e acessos negados são registrados.

## 4. Compatibilidade e interface
Testado em **Chromium** (base do Chrome e do Edge) com automação de navegador, como Administrador e como Usuário Comum:
- computador (1280 px) e celular (390 px): sem rolagem horizontal; menus e tabelas legíveis;
- Usuário Comum: não vê "Cadastrar empresa", "Editar", "Usuários", "Cadastros" nem Asaas; vê e usa "Exportar planilha" e "Exportar resumo em PDF"; `/usuarios` fica bloqueada; alteração via API → 403;
- arquivos Excel e PDF gerados foram **abertos e inspecionados** (leitura do conteúdo e imagem das páginas).

## 5. O que NÃO foi testado (limitações)
1. **Firefox e Safari/WebKit**: não estão instalados no ambiente de teste. O código usa recursos padrão, mas **não houve execução real**. Edge foi coberto só por ser o mesmo motor do Chrome.
2. **Asaas real**: tudo foi validado contra um **Asaas simulado**. Falta o teste no Sandbox com sua chave (ver guia).
3. **Servidor da Hostinger**: os scripts (`instalar-servidor.sh`, `ativar-https.sh`, `backup.sh`, `restaurar.sh`, `atualizar.sh`), o Nginx e o serviço systemd passaram só na checagem de sintaxe (`bash -n`). **Não foram executados em um VPS.** Siga o guia e me envie qualquer erro.
4. **Carga**: não houve teste de muitos usuários simultâneos (o sistema foi dimensionado para uso interno, 1 processo).
5. Webhook do Asaas depende de domínio público com HTTPS; só será exercitado após a implantação.
