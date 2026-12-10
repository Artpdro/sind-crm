import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, ApiError, baixar } from "../api";
import { useAuth, podeEscrever } from "../auth";
import { endereco, fmtCnpj, type Empresa, type Opcao } from "../types";
import ReceitaBadge, { portePorExtenso } from "../components/ReceitaBadge";
import { brl, dataBr } from "../lib-financeiro";

const FIN: Record<string, { rot: string; cor: string }> = {
  em_debito: { rot: "Em débito", cor: "#a33b2d" }, a_vencer: { rot: "Boletos a vencer", cor: "#84662f" },
  em_dia: { rot: "Em dia", cor: "#2f6b3f" }, sem_vinculo: { rot: "Sem dados financeiros", cor: "#77716a" },
};
const CHIPS: [string, string][] = [["", "Todas"], ["em_debito", "Em débito"], ["a_vencer", "Boletos a vencer"], ["em_dia", "Em dia"]];

type Resp = { total: number; page: number; page_size: number; itens: Empresa[] };

export default function Empresas() {
  const { user } = useAuth();
  const [sp] = useSearchParams(); const [revisao, setRevisao] = useState(sp.get("revisao") === "true");
  const [q, setQ] = useState(""); const [cidade, setCidade] = useState(""); const [sit, setSit] = useState(""); const [porte, setPorte] = useState(sp.get("porte_id") ?? "");
  const [grupo, setGrupo] = useState(sp.get("grupo") ?? ""); const [ordem, setOrdem] = useState("nome"); const [asaas, setAsaas] = useState(sp.get("asaas") ?? ""); const [fin, setFin] = useState(sp.get("financeiro") ?? "");
  const [menuExp, setMenuExp] = useState(false); const [exportando, setExportando] = useState(""); const pagBuscada = useRef(0);
  const [page, setPage] = useState(1); const [data, setData] = useState<Resp | null>(null); const [err, setErr] = useState("");
  const [sits, setSits] = useState<Opcao[]>([]); const [portes, setPortes] = useState<Opcao[]>([]); const [grupos, setGrupos] = useState<Opcao[]>([]);
  useEffect(() => {
    api<Opcao[]>("/api/cadastros/situacoes").then(setSits).catch(() => {});
    api<Opcao[]>("/api/cadastros/portes").then(setPortes).catch(() => {});
    api<Opcao[]>("/api/grupos").then(setGrupos).catch(() => {});
  }, []);

  const filtrosQs = useCallback(() => {
    const qs = new URLSearchParams();
    if (q.trim()) qs.set("q", q.trim()); if (cidade.trim()) qs.set("cidade", cidade.trim()); if (sit) qs.set("situacao_id", sit);
    if (porte === "sem") qs.set("sem_porte", "true"); else if (porte) qs.set("porte_id", porte);
    if (grupo) qs.set("categoria_id", grupo);
    if (revisao) qs.set("revisao", "true");
    if (asaas) qs.set("asaas", asaas);
    if (fin) qs.set("financeiro", fin);
    return qs;
  }, [q, cidade, sit, porte, grupo, revisao, asaas, fin]);
  const buscar = useCallback(async (p: number) => {
    pagBuscada.current = p;
    const qs = filtrosQs(); qs.set("page", String(p)); qs.set("page_size", "25"); qs.set("ordem", ordem);
    try { setData(await api<Resp>(`/api/empresas?${qs}`)); setErr(""); } catch (e) { setErr((e as Error).message); }
  }, [filtrosQs, ordem]);
  // Resultados dinâmicos: qualquer mudança de filtro/busca/ordem atualiza a lista sozinha (com pequena espera ao digitar), sem recarregar a página.
  useEffect(() => { const t = setTimeout(() => { setPage(1); void buscar(1); }, 300); return () => clearTimeout(t); }, [buscar]);
  useEffect(() => { if (page !== pagBuscada.current) void buscar(page); }, [page]); // eslint-disable-line react-hooks/exhaustive-deps
  const aplicar = () => { setPage(1); void buscar(1); };
  async function exportar(formato: "xlsx" | "pdf") {
    setMenuExp(false); setExportando(formato); setErr("");
    try { await baixar(`/api/exportar/empresas.${formato}?${filtrosQs()}`, `empresas.${formato}`); }
    catch (e) { setErr(e instanceof ApiError ? e.message : "Não foi possível exportar."); }
    finally { setExportando(""); }
  }
  const paginas = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1;

  return (
    <section>
      <div className="row"><h1>Empresas</h1><div className="row">
        <div className="menu-exportar"><button type="button" className="btn btn-outline" aria-haspopup="menu" aria-expanded={menuExp} disabled={!!exportando} onClick={() => setMenuExp(!menuExp)}>{exportando ? "Gerando arquivo…" : "Exportar planilha ▾"}</button>
          {menuExp && <div role="menu" className="menu-exportar-lista"><button role="menuitem" type="button" onClick={() => void exportar("xlsx")}>Excel (.xlsx)</button><button role="menuitem" type="button" onClick={() => void exportar("pdf")}>PDF (.pdf)</button></div>}</div>
        {podeEscrever(user) && <Link className="btn btn-primary" to="/empresas/nova">Cadastrar empresa</Link>}</div></div>
      <div className="chips" role="group" aria-label="Situação financeira">{CHIPS.map(([v, rot]) => (
        <button key={v} type="button" className={"chip" + (fin === v ? " ativo" : "")} aria-pressed={fin === v} onClick={() => setFin(v)}>{rot}</button>))}
        <label className="chip-sel">Outros<select value={fin === "sem_vinculo" ? "sem_vinculo" : ""} onChange={(e) => setFin(e.target.value || "")}><option value="">—</option><option value="sem_vinculo">Sem dados financeiros</option></select></label></div>
      <form className="card filters" onSubmit={(e) => { e.preventDefault(); aplicar(); }}>
        <label>Buscar<input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Nome, fantasia ou CNPJ" maxLength={100} /></label>
        <label>Cidade<input value={cidade} onChange={(e) => setCidade(e.target.value)} maxLength={150} /></label>
        <label>Situação<select value={sit} onChange={(e) => setSit(e.target.value)}><option value="">Todas</option>{sits.map((s) => <option key={s.id} value={s.id}>{s.nome}</option>)}</select></label>
        <label>Porte<select value={porte} onChange={(e) => setPorte(e.target.value)}><option value="">Todos</option>{portes.map((p) => <option key={p.id} value={p.id}>{p.nome}</option>)}<option value="sem">Não informado</option></select></label>
        <label>Grupo<select value={grupo} onChange={(e) => setGrupo(e.target.value)}><option value="">Todos</option>{grupos.map((g) => <option key={g.id} value={g.id}>{g.nome}</option>)}</select></label>
        <label>{user?.role === "admin" ? "Asaas" : "Cobranças"}<select value={asaas} onChange={(e) => setAsaas(e.target.value)}><option value="">Todas</option><option value="sim">{user?.role === "admin" ? "No Asaas" : "Com cobranças habilitadas"}</option><option value="nao">{user?.role === "admin" ? "Fora do Asaas" : "Sem cobranças habilitadas"}</option></select></label>
        <label>Ordenar por<select value={ordem} onChange={(e) => setOrdem(e.target.value)}>
          <option value="nome">Nome (A–Z)</option><option value="nome_desc">Nome (Z–A)</option><option value="fantasia">Nome fantasia (A–Z)</option><option value="recentes">Cadastradas recentemente</option></select></label>
        <label className="check"><input type="checkbox" checked={revisao} onChange={(e) => setRevisao(e.target.checked)} />Somente para revisão</label>
        <button className="btn btn-primary">Filtrar</button>
      </form>
      {err && <p role="alert" className="error">{err}</p>}
      <p className="muted" aria-live="polite">{data ? `${data.total} empresas encontradas` : "Carregando…"}</p>
      <div className="table-wrap card">
        <table>
          <thead><tr><th>Empresa</th><th>CNPJ</th><th>Endereço</th><th>Situação</th><th>Financeiro</th><th>Porte</th><th>Receita</th></tr></thead>
          <tbody>{data?.itens.map((e) => (
            <tr key={e.id}>
              <td><Link to={`/empresas/${e.id}`}>{e.nome}</Link>{e.precisa_revisao && <span className="badge" style={{ background: "#b45309", marginLeft: 8 }}>Revisar</span>}{e.asaas_vinculada && <span className="badge" style={{ background: "#2f6b3f", marginLeft: 8 }}>{user?.role === "admin" ? "Asaas" : "Cobranças"}</span>}{e.nome_fantasia && <><br /><small className="muted">{e.nome_fantasia}</small></>}</td>
              <td>{fmtCnpj(e.cnpj)}</td><td>{endereco(e)}</td>
              <td>{e.situacao_nome ? <span className="badge" style={{ background: e.situacao_cor ?? "#6b7280" }}>{e.situacao_nome}</span> : "—"}</td>
              <td>{e.situacao_financeira ? <><span className="badge" style={{ background: FIN[e.situacao_financeira].cor }}>{FIN[e.situacao_financeira].rot}</span>
                {!!e.fin_vencido_qtd && <><br /><small style={{ color: FIN.em_debito.cor }}>{brl(e.fin_vencido_centavos)} vencido</small></>}
                {!!e.fin_a_vencer_qtd && <><br /><small className="muted">{brl(e.fin_a_vencer_centavos)} a vencer · {dataBr(e.fin_proximo_vencimento)}</small></>}</> : "—"}</td>
              <td>{e.porte_nome ?? "—"}</td>
              <td><ReceitaBadge e={e} />{portePorExtenso(e) && <><br /><small className="muted">{portePorExtenso(e)}</small></>}</td>
            </tr>))}</tbody>
        </table>
      </div>
      <div className="row pager">
        <button className="btn btn-outline" disabled={page <= 1} onClick={() => setPage(page - 1)}>Anterior</button>
        <span>Página {page} de {paginas}</span>
        <button className="btn btn-outline" disabled={page >= paginas} onClick={() => setPage(page + 1)}>Próxima</button>
      </div>
    </section>
  );
}
