import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { api, ApiError } from "../api";
import { CodigoDeBarras } from "./barras";
import { EVENTO_PT, GRUPO_COR, GRUPO_PT, ORIGEM_PT, STATUS_PT, brl, copiar, dataBr, novaChave } from "../lib-financeiro";

type Cobranca = {
  asaas_id: string; parcelamento_id: string | null; numero_parcela: number | null; forma: string; status: string; grupo: string; valor_centavos: number;
  vencimento: string; data_pagamento: string | null; data_emissao: string | null; descricao: string | null; link_fatura: string | null; link_boleto: string | null;
  editavel: boolean; removida: boolean; desconto: { value: number; type: string; dueDateLimitDays: number } | null; juros: { value: number } | null; multa: { value: number; type: string } | null;
};
type Resumo = Record<"pendente" | "vencida" | "paga" | "estornada", { valor_centavos: number; quantidade: number }> & { canceladas: number };
type Dados = {
  configurado: boolean; ambiente: string; vinculada: boolean; removido_no_asaas: boolean; sincronizado_em: string | null; resumo: Resumo; cobrancas: Cobranca[];
  parcelamentos: { asaas_id: string; parcelas: number | null; valor_parcela_centavos: number | null; valor_total_centavos: number | null; descricao: string | null; geradas: number }[];
  historico: { id: number; cobranca_id: string; origem: string; evento: string; status_antes: string | null; status_depois: string | null; valor_antes: number | null; valor_depois: number | null; vencimento_antes: string | null; vencimento_depois: string | null; usuario: string | null; created_at: string; descricao: string | null }[];
};

const num = (s: string) => Number(s.replace(/\./g, "").replace(",", "."));
const hoje = () => new Date().toISOString().slice(0, 10);

export default function Financeiro({ empresaId, escreve, admin, temCnpj }: { empresaId: number; escreve: boolean; admin: boolean; temCnpj: boolean }) {
  const [d, setD] = useState<Dados | null>(null); const [err, setErr] = useState(""); const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(""); const [filtro, setFiltro] = useState("todas");
  const [abrirForm, setAbrirForm] = useState(false); const [aberta, setAberta] = useState<string | null>(null);
  const [linha, setLinha] = useState<{ linha_digitavel: string | null; codigo_barras: string | null } | null>(null);
  const base = `/api/asaas/empresas/${empresaId}`;

  const carregar = useCallback(async () => {
    try { setD(await api<Dados>(`${base}/financeiro`)); setErr(""); } catch (x) { setErr((x as Error).message); }
  }, [base]);
  useEffect(() => { void carregar(); }, [carregar]);

  async function acao(nome: string, f: () => Promise<unknown>, ok: string) {
    setBusy(nome); setErr(""); setMsg("");
    try { await f(); setMsg(ok); await carregar(); } catch (x) { setErr(x instanceof ApiError ? x.message : "Falha de conexão."); } finally { setBusy(""); }
  }
  const enviar = () => acao("enviar", () => api(`${base}/enviar`, { method: "POST" }), "Empresa habilitada para cobranças.");
  const atualizar = () => acao("sync", async () => { const r = await api<{ criadas: number; alteradas: number }>(`${base}/sincronizar`, { method: "POST" }); setMsg(`Atualizado: ${r.criadas} nova(s), ${r.alteradas} alterada(s).`); }, "");
  const cancelar = (c: Cobranca) => confirm(`Cancelar a cobrança de ${brl(c.valor_centavos)} (venc. ${dataBr(c.vencimento)}) ?`) &&
    acao("c" + c.asaas_id, () => api(`${base}/cobrancas/${c.asaas_id}`, { method: "DELETE" }), "Cobrança cancelada.");
  const restaurar = (c: Cobranca) => acao("c" + c.asaas_id, () => api(`${base}/cobrancas/${c.asaas_id}/restaurar`, { method: "POST" }), "Cobrança restaurada.");
  const status = (c: Cobranca) => acao("c" + c.asaas_id, () => api(`${base}/cobrancas/${c.asaas_id}/atualizar`, { method: "POST" }), "Situação atualizada.");
  async function verLinha(c: Cobranca) {
    if (aberta === c.asaas_id) { setAberta(null); return; }
    setAberta(c.asaas_id); setLinha(null); setErr("");
    try { setLinha(await api(`${base}/cobrancas/${c.asaas_id}/linha-digitavel`)); } catch (x) { setErr((x as Error).message); }
  }

  const lista = useMemo(() => (d?.cobrancas ?? []).filter((c) => filtro === "todas" || c.grupo === filtro), [d, filtro]);
  if (!d) return err ? <p role="alert" className="error">{err}</p> : <p className="muted">Carregando…</p>;

  return (
    <div className="fin">
      <div className="row">
        <h2>Financeiro{admin && <span className="badge" style={{ background: d.ambiente === "producao" ? "#2f6b3f" : "#84662f", marginLeft: 8 }}>{d.ambiente === "producao" ? "Asaas · produção" : "Asaas · sandbox (testes)"}</span>}</h2>
        <div className="row">
          {d.vinculada && <button className="btn btn-outline" onClick={atualizar} disabled={!!busy}>{busy === "sync" ? "Atualizando…" : "Atualizar valores"}</button>}
          {escreve && d.vinculada && !d.removido_no_asaas && <button className="btn btn-primary" onClick={() => setAbrirForm((v) => !v)}>{abrirForm ? "Fechar" : "Nova cobrança"}</button>}
        </div>
      </div>
      <details className="passo-a-passo">
        <summary>Passo a passo: como cobrar uma empresa</summary>
        <ol className="passos">
          <li><span className="marca">1</span><div><strong>Habilite a empresa</strong><br /><span className="muted">Se aparecer o aviso “ainda não está habilitada”, confira se o CNPJ está cadastrado e clique em “Habilitar cobranças”. Isso é feito só uma vez.</span></div></li>
          <li><span className="marca">2</span><div><strong>Clique em “Nova cobrança”</strong><br /><span className="muted">Informe o valor, o vencimento e uma descrição (ex.: “Contribuição sindical 2026”). Desconto, juros e multa são opcionais. Para dividir, marque “Parcelado”.</span></div></li>
          <li><span className="marca">3</span><div><strong>Gere o boleto</strong><br /><span className="muted">Clique em “Gerar boleto”. Ele aparece na lista logo abaixo.</span></div></li>
          <li><span className="marca">4</span><div><strong>Envie ao cliente</strong><br /><span className="muted">Use “Ver boleto” ou “Baixar” (PDF), ou “Linha digitável” para copiar o código e mandar por mensagem.</span></div></li>
          <li><span className="marca">5</span><div><strong>Acompanhe o pagamento</strong><br /><span className="muted">Os cartões no topo mostram o que está pendente, vencido e recebido. Clique em um deles para filtrar a lista. Se precisar, use “Atualizar valores”.</span></div></li>
          <li><span className="marca">6</span><div><strong>Corrigiu algo errado?</strong><br /><span className="muted">“Editar” altera valor, vencimento e descrição de uma cobrança em aberto. “Cancelar” só pode ser feito pelo administrador.</span></div></li>
        </ol>
      </details>
      {err && <p role="alert" className="error">{err}</p>}
      {msg && <p role="status" className="ok-msg">{msg}</p>}

      {!d.configurado && <div className="card aviso-box">{admin
        ? <p><strong>Integração não configurada.</strong> Informe a chave de API no arquivo <code>.env</code> (<code>ASAAS_API_KEY</code>) e reinicie o sistema.</p>
        : <p><strong>O financeiro ainda não está disponível.</strong> Avise o administrador do sistema.</p>}</div>}
      {d.configurado && !d.vinculada && (
        <div className="card aviso-box"><p><strong>Esta empresa ainda não está habilitada para cobranças.</strong> {admin ? "Ao enviar, o sistema procura um cliente com o mesmo CNPJ no Asaas (e vincula) e só cria um novo se não achar." : "Clique em “Habilitar cobranças” para poder gerar boletos para ela."}</p>
          {!temCnpj ? <p className="muted">É preciso cadastrar o CNPJ da empresa antes.</p> : escreve ? <button className="btn btn-primary" onClick={enviar} disabled={!!busy}>{busy === "enviar" ? "Enviando…" : admin ? "Enviar ao Asaas" : "Habilitar cobranças"}</button> : <p className="muted">Peça a um operador para enviar.</p>}</div>)}
      {d.removido_no_asaas && <div className="card aviso-box"><p>Este cliente foi desativado no sistema financeiro. O histórico abaixo foi mantido, mas não é possível gerar novas cobranças. Fale com o administrador.</p></div>}

      {d.vinculada && (<>
        <div className="fin-cards">
          {(["pendente", "vencida", "paga"] as const).map((g) => (
            <button key={g} type="button" className={"fin-card" + (filtro === g ? " ativo" : "")} style={{ borderTopColor: GRUPO_COR[g] }} onClick={() => setFiltro(filtro === g ? "todas" : g)}>
              <span className="muted">{g === "pendente" ? "Pendente" : g === "vencida" ? "Vencido" : "Recebido"}</span>
              <strong style={{ color: GRUPO_COR[g] }}>{brl(d.resumo[g].valor_centavos)}</strong>
              <span className="muted">{d.resumo[g].quantidade} cobrança(s)</span></button>))}
          <div className="fin-card" style={{ borderTopColor: GRUPO_COR.estornada }}><span className="muted">Estornado / cancelado</span>
            <strong>{brl(d.resumo.estornada.valor_centavos)}</strong><span className="muted">{d.resumo.estornada.quantidade} estornada(s) · {d.resumo.canceladas} cancelada(s)</span></div>
        </div>
        {d.sincronizado_em && <p className="muted">{admin ? `Cliente sincronizado com o Asaas em ${dataBr(d.sincronizado_em)}. Os pagamentos se atualizam sozinhos (webhook e conferência automática).` : `Valores atualizados em ${dataBr(d.sincronizado_em)}. Os pagamentos aparecem aqui automaticamente.`}</p>}

        {abrirForm && <NovaCobranca base={base} onFeito={(m) => { setAbrirForm(false); setMsg(m); void carregar(); }} setErr={setErr} />}

        <article className="card">
          <div className="row"><h3>Cobranças</h3>
            <div className="chips">{["todas", "pendente", "vencida", "paga", "estornada", "cancelada"].map((g) => (
              <button key={g} type="button" className={"chip" + (filtro === g ? " ativo" : "")} onClick={() => setFiltro(g)}>{g === "todas" ? "Todas" : GRUPO_PT[g]}</button>))}</div></div>
          {lista.length === 0 ? <p className="muted">Nenhuma cobrança {filtro === "todas" ? "" : "neste filtro"}.</p> : (
            <div className="table-wrap"><table className="tabela">
              <thead><tr><th>Descrição</th><th>Vencimento</th><th>Valor</th><th>Pagamento</th><th>Situação</th><th>Ações</th></tr></thead>
              <tbody>{lista.map((c) => (<>
                <tr key={c.asaas_id} className={c.removida ? "riscada" : ""}>
                  <td>{c.descricao || "—"}{c.numero_parcela ? <span className="muted"> · parcela {c.numero_parcela}</span> : null}</td>
                  <td>{dataBr(c.vencimento)}</td><td>{brl(c.valor_centavos)}</td><td>{dataBr(c.data_pagamento)}</td>
                  <td><span className="badge" style={{ background: GRUPO_COR[c.grupo] }}>{c.removida ? "Cancelada" : STATUS_PT[c.status] ?? c.status}</span></td>
                  <td className="acoes">
                    {!c.removida && c.link_boleto && <><a href={`${base}/cobrancas/${c.asaas_id}/boleto.pdf`} target="_blank" rel="noopener noreferrer">Ver boleto</a>
                      <a href={`${base}/cobrancas/${c.asaas_id}/boleto.pdf?baixar=1`}>Baixar</a></>}
                    {!c.removida && c.forma === "BOLETO" && <button type="button" className="btn-link" onClick={() => void verLinha(c)}>{aberta === c.asaas_id ? "Ocultar código" : "Linha digitável"}</button>}
                    {!c.removida && c.link_fatura && <a href={c.link_fatura} target="_blank" rel="noopener noreferrer">Fatura</a>}
                    {!c.removida && <button type="button" className="btn-link" disabled={!!busy} onClick={() => void status(c)}>Atualizar</button>}
                    {escreve && c.editavel && <Editar base={base} c={c} onFeito={(m) => { setMsg(m); void carregar(); }} setErr={setErr} />}
                    {admin && !c.removida && <button type="button" className="btn-link perigo" disabled={!!busy} onClick={() => void cancelar(c)}>Cancelar</button>}
                    {admin && c.removida && <button type="button" className="btn-link" disabled={!!busy} onClick={() => void restaurar(c)}>Restaurar</button>}
                  </td></tr>
                {aberta === c.asaas_id && (<tr key={c.asaas_id + "x"}><td colSpan={6}><CodigoBoleto linha={linha} /></td></tr>)}</>))}</tbody></table></div>)}
        </article>

        {d.parcelamentos.length > 0 && (
          <article className="card"><h3>Parcelamentos</h3>
            <ul className="lista-simples">{d.parcelamentos.map((p) => (
              <li key={p.asaas_id}>{p.descricao || "Parcelamento"} · {p.parcelas ?? "?"}x{p.valor_parcela_centavos ? ` de ${brl(p.valor_parcela_centavos)}` : ""} ({p.geradas} gerada(s)) ·{" "}
                <a href={`${base}/parcelamentos/${p.asaas_id}/carne.pdf`}>Baixar carnê (PDF)</a></li>))}</ul></article>)}

        <article className="card"><h3>Histórico de alterações financeiras</h3>
          {d.historico.length === 0 ? <p className="muted">Nada registrado ainda.</p> : (
            <ol className="timeline">{d.historico.map((h) => (
              <li key={h.id}><strong>{dataBr(h.created_at)}</strong> · {EVENTO_PT[h.evento] ?? h.evento} <span className="muted">({admin ? `${ORIGEM_PT[h.origem] ?? h.origem}${h.usuario ? " · " : ""}` : ""}{h.usuario ?? ""})</span>
                <div className="muted">{h.descricao || "Cobrança"} · {h.valor_depois !== null ? brl(h.valor_depois) : ""} · venc. {dataBr(h.vencimento_depois)}
                  {!h.status_antes && h.status_depois && <> · {STATUS_PT[h.status_depois] ?? h.status_depois}</>}
                  {h.status_antes && h.status_antes !== h.status_depois && <> · {STATUS_PT[h.status_antes] ?? h.status_antes} → {h.status_depois ? STATUS_PT[h.status_depois] ?? h.status_depois : "—"}</>}
                  {h.valor_antes !== null && h.valor_antes !== h.valor_depois && <> · valor {brl(h.valor_antes)} → {brl(h.valor_depois)}</>}
                  {h.vencimento_antes && h.vencimento_antes !== h.vencimento_depois && <> · venc. {dataBr(h.vencimento_antes)} → {dataBr(h.vencimento_depois)}</>}</div></li>))}</ol>)}
        </article>
      </>)}
    </div>
  );
}

function CodigoBoleto({ linha }: { linha: { linha_digitavel: string | null; codigo_barras: string | null } | null }) {
  const [copiado, setCopiado] = useState(false);
  if (!linha) return <p className="muted">Consultando o código do boleto…</p>;
  if (!linha.linha_digitavel) return <p className="muted">O boleto ainda está sendo registrado. Tente novamente em instantes.</p>;
  return (
    <div className="codigo-boleto">
      <p><strong>Linha digitável</strong></p>
      <p className="linha-dig">{linha.linha_digitavel}</p>
      <button type="button" className="btn btn-outline" onClick={async () => { setCopiado(await copiar(linha.linha_digitavel!.replace(/\D/g, ""))); setTimeout(() => setCopiado(false), 2500); }}>{copiado ? "Copiado!" : "Copiar linha digitável"}</button>
      {linha.codigo_barras && <><p><strong>Código de barras</strong></p><CodigoDeBarras codigo={linha.codigo_barras} /></>}
    </div>
  );
}

function NovaCobranca({ base, onFeito, setErr }: { base: string; onFeito: (m: string) => void; setErr: (s: string) => void }) {
  const chave = useRef(novaChave()); const enviando = useRef(false);
  const [valor, setValor] = useState(""); const [desc, setDesc] = useState(""); const [venc, setVenc] = useState("");
  const [dv, setDv] = useState(""); const [dt, setDt] = useState("FIXED"); const [dd, setDd] = useState("0");
  const [juros, setJuros] = useState(""); const [multa, setMulta] = useState("");
  const [parcelado, setParcelado] = useState(false); const [np, setNp] = useState("2"); const [modo, setModo] = useState("parcela");
  const [salvando, setSalvando] = useState(false);

  async function criar(ev: FormEvent) {
    ev.preventDefault(); if (enviando.current) return; setErr("");
    const v = num(valor); if (!isFinite(v) || v <= 0) return setErr("Informe um valor maior que zero (ex.: 1.250,00).");
    if (!venc || venc < hoje()) return setErr("Informe o vencimento (hoje em diante).");
    const corpo: Record<string, unknown> = { chave: chave.current, valor: v, descricao: desc.trim(), vencimento: venc };
    if (dv) { corpo.desconto_valor = num(dv); corpo.desconto_tipo = dt; corpo.desconto_dias = Number(dd) || 0; }
    if (juros) corpo.juros_percentual = num(juros);
    if (multa) corpo.multa_valor = num(multa);
    if (parcelado) { corpo.parcelas = Number(np); corpo.valor_e_total = modo === "total"; }
    enviando.current = true; setSalvando(true);
    try {
      const r = await api<{ repetida: boolean; parcelas_criadas: number }>(`${base}/cobrancas`, { method: "POST", body: corpo });
      chave.current = novaChave();  // só troca a chave depois do sucesso: tentar de novo após falha NÃO duplica
      onFeito(r.repetida ? "Esta cobrança já havia sido criada (nada duplicado)." : parcelado ? `${r.parcelas_criadas} parcelas criadas.` : "Boleto gerado.");
    } catch (x) { setErr(x instanceof ApiError ? x.message : "Falha de conexão. Pode tentar de novo: a cobrança não será duplicada."); }
    finally { enviando.current = false; setSalvando(false); }
  }
  return (
    <form className="card form-grid" onSubmit={criar}>
      <h3 className="full">Nova cobrança (boleto)</h3>
      <label>Valor (R$)<input inputMode="decimal" value={valor} onChange={(e) => setValor(e.target.value)} placeholder="1.250,00" required /></label>
      <label>Vencimento<input type="date" min={hoje()} value={venc} onChange={(e) => setVenc(e.target.value)} required /></label>
      <label className="full">Descrição<input value={desc} maxLength={500} onChange={(e) => setDesc(e.target.value)} placeholder="Ex.: Contribuição sindical 2026" required /></label>
      <label>Desconto<input inputMode="decimal" value={dv} onChange={(e) => setDv(e.target.value)} placeholder="opcional" /></label>
      <label>Tipo do desconto<select value={dt} onChange={(e) => setDt(e.target.value)}><option value="FIXED">Valor fixo (R$)</option><option value="PERCENTAGE">Percentual (%)</option></select></label>
      <label>Desconto válido até (dias antes do venc.)<input type="number" min={0} max={60} value={dd} onChange={(e) => setDd(e.target.value)} disabled={!dv} /></label>
      <label>Juros por atraso (% ao mês)<input inputMode="decimal" value={juros} onChange={(e) => setJuros(e.target.value)} placeholder="opcional" /></label>
      <label>Multa por atraso (%)<input inputMode="decimal" value={multa} onChange={(e) => setMulta(e.target.value)} placeholder="opcional" /></label>
      <label className="check full"><input type="checkbox" checked={parcelado} onChange={(e) => setParcelado(e.target.checked)} /> Parcelar (gera um carnê em PDF)</label>
      {parcelado && (<>
        <label>Nº de parcelas<input type="number" min={2} max={24} value={np} onChange={(e) => setNp(e.target.value)} /></label>
        <label>O valor informado é<select value={modo} onChange={(e) => setModo(e.target.value)}><option value="parcela">de cada parcela</option><option value="total">o total (dividido)</option></select></label></>)}
      <p className="muted full">O boleto é gerado na hora e fica vinculado a esta empresa. Os campos de desconto, juros e multa são opcionais.</p>
      <div className="full"><button className="btn btn-primary" disabled={salvando}>{salvando ? "Gerando boleto…" : "Gerar boleto"}</button></div>
    </form>
  );
}

function Editar({ base, c, onFeito, setErr }: { base: string; c: Cobranca; onFeito: (m: string) => void; setErr: (s: string) => void }) {
  const [aberto, setAberto] = useState(false); const [v, setV] = useState((c.valor_centavos / 100).toFixed(2).replace(".", ","));
  const [venc, setVenc] = useState(c.vencimento); const [desc, setDesc] = useState(c.descricao ?? ""); const [salvando, setSalvando] = useState(false);
  async function salvar(ev: FormEvent) {
    ev.preventDefault(); setErr(""); setSalvando(true);
    try {
      await api(`${base}/cobrancas/${c.asaas_id}`, { method: "PATCH", body: { valor: num(v), vencimento: venc, descricao: desc.trim() || undefined,
        ...(c.desconto ? { desconto_valor: c.desconto.value, desconto_tipo: c.desconto.type, desconto_dias: c.desconto.dueDateLimitDays } : {}),
        ...(c.juros ? { juros_percentual: c.juros.value } : {}), ...(c.multa ? { multa_valor: c.multa.value, multa_tipo: c.multa.type } : {}) } });
      setAberto(false); onFeito("Cobrança atualizada.");
    } catch (x) { setErr(x instanceof ApiError ? x.message : "Falha de conexão."); } finally { setSalvando(false); }
  }
  if (!aberto) return <button type="button" className="btn-link" onClick={() => setAberto(true)}>Editar</button>;
  return (
    <form className="editar-inline" onSubmit={salvar}>
      <label>Valor<input value={v} onChange={(e) => setV(e.target.value)} inputMode="decimal" /></label>
      <label>Vencimento<input type="date" min={hoje()} value={venc} onChange={(e) => setVenc(e.target.value)} /></label>
      <label>Descrição<input value={desc} maxLength={500} onChange={(e) => setDesc(e.target.value)} /></label>
      <button className="btn btn-primary" disabled={salvando}>Salvar</button> <button type="button" className="btn btn-outline" onClick={() => setAberto(false)}>Fechar</button>
    </form>
  );
}
