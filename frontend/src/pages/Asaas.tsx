import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, ApiError } from "../api";
import { Link } from "react-router-dom";
import { ehSuper, useAuth } from "../auth";
import { dataBr } from "../lib-financeiro";

type Sync = { id: number; tipo: string; origem: string; situacao: string; resumo: { clientes?: Record<string, unknown>; cobrancas?: Record<string, number>; eventos_reprocessados?: number } | null; erro: string | null; iniciado_em: string; finalizado_em: string | null };
type Status = { configurado: boolean; ambiente: string; webhook_token_configurado: boolean; sincronizando: boolean; empresas_vinculadas: number; cobrancas: number;
  eventos_recebidos: number; eventos_com_erro: number; ultimo_evento_em: string | null; sync_automatica_minutos: number; ultimas_sincronizacoes: Sync[] };
type Evento = { id: number; evento: string; pagamento_id: string | null; situacao: string; tentativas: number; erro: string | null; recebido_em: string };
type Falha = { operacao: string; status_http: number | null; mensagem: string; created_at: string };

const MOTIVO: Record<string, string> = { cpf: "Cliente com CPF (o sistema é de empresas)", sem_documento: "Sem CPF/CNPJ", cnpj_invalido: "CNPJ inválido",
  cnpj_duplicado_no_asaas: "CNPJ repetido em outro cliente do Asaas", excluida_localmente: "Empresa excluída aqui", sem_nome: "Sem nome", sem_id: "Sem identificador" };

const TIPO: Record<string, string> = { completa: "Tudo", clientes: "Só empresas", cobrancas: "Só cobranças" };
const ORIGEM: Record<string, string> = { manual: "Você clicou", automatica: "Automática" };
const RESULT: Record<string, string> = { ok: "Concluída", rodando: "Em andamento", erro: "Com erro", falhou: "Com erro" };
const AVISO: Record<string, string> = { PAYMENT_RECEIVED: "Pagamento recebido", PAYMENT_CONFIRMED: "Pagamento confirmado", PAYMENT_CREATED: "Cobrança criada",
  PAYMENT_UPDATED: "Cobrança alterada", PAYMENT_OVERDUE: "Cobrança venceu", PAYMENT_DELETED: "Cobrança removida", PAYMENT_REFUNDED: "Pagamento estornado",
  PAYMENT_RESTORED: "Cobrança restaurada", PAYMENT_ANTICIPATED: "Pagamento antecipado" };
const SIT_AVISO: Record<string, string> = { processado: "Registrado", processada: "Registrado", pendente: "Aguardando", recebido: "Aguardando", erro: "Com problema", ignorado: "Ignorado" };

export default function Asaas() {
  const { user } = useAuth(); const super_ = ehSuper(user);
  const [ev, setEv] = useState<Evento[]>([]); const [falhas, setFalhas] = useState<Falha[]>([]);
  const [s, setS] = useState<Status | null>(null); const [err, setErr] = useState(""); const [msg, setMsg] = useState("");
  const [ign, setIgn] = useState<{ ignoradas: Record<string, number>; exemplos: { asaas_id: string; nome: string; motivo: string }[] } | null>(null);

  const carregar = useCallback(async () => {
    try {
      setS(await api<Status>("/api/asaas/status")); setIgn(await api("/api/asaas/ignorados"));
      setEv(await api<Evento[]>("/api/asaas/eventos")); setFalhas(await api<Falha[]>("/api/asaas/falhas"));
    } catch (x) { setErr((x as Error).message); }
  }, []);
  useEffect(() => { void carregar(); }, [carregar]);
  useEffect(() => { if (!s?.sincronizando) return; const t = setInterval(() => void carregar(), 2500); return () => clearInterval(t); }, [s?.sincronizando, carregar]);

  async function sincronizar(tipo: string) {
    setErr(""); setMsg("");
    try { await api(`/api/asaas/sincronizar?tipo=${tipo}`, { method: "POST" }); setMsg("Atualização iniciada. Esta tela se atualiza sozinha."); setTimeout(() => void carregar(), 800); }
    catch (x) { setErr(x instanceof ApiError ? x.message : "Falha de conexão."); }
  }
  async function registrar(e: FormEvent) {
    e.preventDefault(); setErr(""); setMsg("");
    try { const r = await api<{ atualizado: boolean }>("/api/asaas/webhook/registrar", { method: "POST", body: {} }); setMsg(r.atualizado ? "Aviso imediato atualizado no Asaas." : "Aviso imediato ativado no Asaas."); }
    catch (x) { setErr(x instanceof ApiError ? x.message : "Falha de conexão."); }
  }
  if (!s) return err ? <p role="alert" className="error">{err}</p> : <p className="muted">Carregando…</p>;
  const ult = s.ultimas_sincronizacoes[0];
  const nIgn = ign ? Object.values(ign.ignoradas).reduce((a, b) => a + b, 0) : 0;

  return (
    <section>
      <h1>Integração com o Asaas{user?.sindicato ? ` — ${user.sindicato.nome}` : ""}</h1>
      <p className="muted">Esta é a conta do Asaas do sindicato em que você está trabalhando. Cada sindicato tem a sua própria conta; os dados de um nunca aparecem no outro.</p>
      {err && <p role="alert" className="error">{err}</p>}{msg && <p role="status" className="ok-msg">{msg}</p>}
      <ol className="passos" aria-label="Como está a ligação com o Asaas">
        <li><span className={"marca " + (s.configurado ? "ok" : "pendente")}>{s.configurado ? "✓" : "1"}</span><div><strong>Ligação com o Asaas</strong><br />
          <span className="muted">{s.configurado ? "Pronta: o sistema já consegue conversar com o Asaas." : (super_ ? <>Ainda não liberada. Cadastre a chave do Asaas deste sindicato na tela <Link to="/sindicatos">Sindicatos</Link>.</> : "Ainda não liberada. Peça ao superadministrador para cadastrar a chave do Asaas deste sindicato.")}</span></div></li>
        <li><span className={"marca " + (s.empresas_vinculadas > 0 ? "ok" : "pendente")}>{s.empresas_vinculadas > 0 ? "✓" : "2"}</span><div><strong>Empresas trazidas do Asaas</strong><br />
          <span className="muted">{s.empresas_vinculadas > 0 ? `${s.empresas_vinculadas} empresa(s) já ligada(s) ao Asaas.` : "Clique em “Atualizar tudo agora” abaixo."}</span></div></li>
        <li><span className={"marca " + (s.eventos_recebidos > 0 ? "ok" : "")}>{s.eventos_recebidos > 0 ? "✓" : "3"}</span><div><strong>Aviso imediato de pagamento (opcional)</strong><br />
          <span className="muted">{s.eventos_recebidos > 0 ? "Funcionando: os pagamentos aparecem assim que acontecem." : "Não é obrigatório. Sem ele, o sistema confere os pagamentos sozinho de tempos em tempos."}</span></div></li>
      </ol>
      <div className="grid2">
        <article className="card"><h2>Como está agora</h2><dl>
          <dt>Acesso ao Asaas</dt><dd>{s.configurado ? "Liberado" : <span className="error">Não liberado — {super_ ? "cadastre a chave na tela Sindicatos" : "peça ao superadministrador para cadastrar a chave"}</span>}</dd>
          <dt>Modo</dt><dd><span className="badge" style={{ background: s.ambiente === "producao" ? "#2f6b3f" : "#84662f" }}>{s.ambiente === "producao" ? "Valendo (cobranças reais)" : "Teste (não cobra de verdade)"}</span></dd>
          <dt>Empresas ligadas ao Asaas</dt><dd>{s.empresas_vinculadas}</dd><dt>Cobranças guardadas aqui</dt><dd>{s.cobrancas}</dd>
          <dt>Atualização automática</dt><dd>{s.sync_automatica_minutos > 0 ? `a cada ${Math.max(s.sync_automatica_minutos, 5)} minutos` : "desligada"}</dd></dl>
          <div className="row">
            <button className="btn btn-primary" disabled={!s.configurado || s.sincronizando} onClick={() => void sincronizar("completa")}>{s.sincronizando ? "Atualizando…" : "Atualizar tudo agora"}</button>
            <button className="btn btn-outline" disabled={!s.configurado || s.sincronizando} onClick={() => void sincronizar("clientes")}>Só empresas</button>
            <button className="btn btn-outline" disabled={!s.configurado || s.sincronizando} onClick={() => void sincronizar("cobrancas")}>Só cobranças</button></div></article>
        <article className="card"><h2>Aviso imediato de pagamento (opcional)</h2>
          <p className="muted">Normalmente o sistema confere os pagamentos sozinho de tempos em tempos, e isso já basta. Se você quiser ver o pagamento <strong>no mesmo instante</strong> em que o cliente paga, o Asaas precisa conseguir mandar um aviso ao sistema, e para isso o sistema precisa estar <strong>disponível na internet</strong> (por exemplo, instalado no servidor da hospedagem). Se o sistema roda só em um computador, pode ignorar esta parte.</p>
          <dl><dt>Senha de segurança do aviso</dt><dd>{s.webhook_token_configurado ? "Definida" : <span className="error">Ainda não definida — clique em “Ativar aviso imediato” abaixo</span>}</dd>
            <dt>Avisos recebidos</dt><dd>{s.eventos_recebidos}{s.eventos_com_erro ? <span className="error"> · {s.eventos_com_erro} com problema (o sistema tenta de novo sozinho)</span> : ""}</dd>
            <dt>Último aviso</dt><dd>{s.ultimo_evento_em ? dataBr(s.ultimo_evento_em) : "nenhum ainda"}</dd></dl>
          <form className="form-grid" onSubmit={registrar}>
            <div className="full"><button className="btn btn-outline" disabled={!s.configurado}>Ativar aviso imediato no Asaas</button></div></form></article>
      </div>

      <article className="card"><h2>Últimas atualizações</h2>
        {s.ultimas_sincronizacoes.length === 0 ? <p className="muted">Nenhuma ainda.</p> : (
          <div className="table-wrap"><table><thead><tr><th>Quando</th><th>O que atualizou</th><th>Como começou</th><th>Resultado</th><th>O que mudou</th></tr></thead>
            <tbody>{s.ultimas_sincronizacoes.map((r) => (
              <tr key={r.id}><td>{dataBr(r.iniciado_em)}</td><td>{TIPO[r.tipo] ?? r.tipo}</td><td>{ORIGEM[r.origem] ?? r.origem}</td>
                <td><span className="badge" style={{ background: r.situacao === "ok" ? "#2f6b3f" : r.situacao === "rodando" ? "#84662f" : "#a33b2d" }}>{RESULT[r.situacao] ?? r.situacao}</span>{r.erro && <small className="error"> {r.erro}</small>}</td>
                <td><small>{r.resumo?.clientes ? `Empresas: ${r.resumo.clientes.criadas} novas, ${r.resumo.clientes.atualizadas} atualizadas, ${r.resumo.clientes.iguais} sem mudança. ` : ""}
                  {r.resumo?.cobrancas ? `Cobranças: ${r.resumo.cobrancas.criadas} novas, ${r.resumo.cobrancas.alteradas} alteradas.` : ""}</small></td></tr>))}</tbody></table></div>)}
        {ult?.resumo?.clientes && <p className="muted">No Asaas, o total na última atualização era de {String(ult.resumo.clientes.total_asaas)} cliente(s).</p>}</article>

      {nIgn > 0 && ign && (<article className="card"><h2>Clientes do Asaas que não viraram empresa ({nIgn})</h2>
        <ul>{Object.entries(ign.ignoradas).map(([k, n]) => <li key={k}>{MOTIVO[k] ?? k}: <strong>{n}</strong></li>)}</ul>
        {ign.exemplos.length > 0 && <details><summary>Ver exemplos</summary><ul>{ign.exemplos.map((x, i) => <li key={i}>{x.nome ?? x.asaas_id} — {MOTIVO[x.motivo] ?? x.motivo}</li>)}</ul></details>}</article>)}

      <article className="card"><h2>Avisos de pagamento recebidos (últimos 100)</h2>
        {ev.length === 0 ? <p className="muted">Nenhum aviso recebido ainda.</p> : (
          <div className="table-wrap"><table><thead><tr><th>Quando</th><th>O que aconteceu</th><th>Cobrança</th><th>Situação</th></tr></thead>
            <tbody>{ev.map((e) => (<tr key={e.id}><td>{dataBr(e.recebido_em)}</td><td>{AVISO[e.evento] ?? e.evento}</td><td>{e.pagamento_id ?? "—"}</td>
              <td>{SIT_AVISO[e.situacao] ?? e.situacao}{e.tentativas > 1 ? ` (${e.tentativas} tentativas)` : ""}{e.erro && <small className="error"> {e.erro}</small>}</td></tr>))}</tbody></table></div>)}</article>

      <article className="card"><h2>Problemas ao conversar com o Asaas</h2>
        {falhas.length === 0 ? <p className="muted">Nenhum problema registrado.</p> : <ul>{falhas.map((f, i) => <li key={i}>{dataBr(f.created_at)} · {f.operacao}{f.status_http ? ` · código ${f.status_http}` : ""} · {f.mensagem}</li>)}</ul>}</article>
    </section>
  );
}
