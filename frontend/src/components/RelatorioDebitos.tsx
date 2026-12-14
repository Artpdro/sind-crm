import { useCallback, useEffect, useState } from "react";
import { api, ApiError, baixar } from "../api";
import { brl, dataBr } from "../lib-financeiro";

type Item = { asaas_id: string; descricao: string | null; valor_centavos: number; vencimento: string; data_pagamento: string | null; situacao: "paga" | "em_aberto" | "vencida"; situacao_rotulo: string; numero_parcela: number | null };
type Relatorio = {
  itens: Item[];
  resumo: { total_debitos_centavos: number; total_pago_centavos: number; saldo_pendente_centavos: number; vencidos_qtd: number; vencidos_centavos: number; lancamentos: number; estornadas_ignoradas: number };
};
const COR: Record<string, string> = { paga: "#2f6b3f", vencida: "#a33b2d", em_aberto: "#84662f" };
const SITUACOES: [string, string][] = [["todas", "Todas"], ["vencida", "Vencidas"], ["em_aberto", "Em aberto"], ["paga", "Pagas"]];

export default function RelatorioDebitos({ empresaId }: { empresaId: number }) {
  const [sit, setSit] = useState("todas"); const [de, setDe] = useState(""); const [ate, setAte] = useState(""); const [ordem, setOrdem] = useState("asc");
  const [r, setR] = useState<Relatorio | null>(null); const [err, setErr] = useState(""); const [baixando, setBaixando] = useState("");

  const qs = useCallback(() => {
    const p = new URLSearchParams();
    if (sit !== "todas") p.set("situacao", sit);
    if (de) p.set("de", de);
    if (ate) p.set("ate", ate);
    p.set("ordem", ordem);
    return p.toString();
  }, [sit, de, ate, ordem]);

  useEffect(() => {
    let vivo = true;
    if (de && ate && de > ate) { setErr("A data inicial não pode ser depois da data final."); return; }
    api<Relatorio>(`/api/asaas/empresas/${empresaId}/debitos?${qs()}`)
      .then((x) => { if (vivo) { setR(x); setErr(""); } })
      .catch((x) => { if (vivo) setErr(x instanceof ApiError ? x.message : "Falha de conexão."); });
    return () => { vivo = false; };
  }, [empresaId, qs, de, ate]);

  async function exportar(fmt: "pdf" | "xlsx") {
    setBaixando(fmt); setErr("");
    try { await baixar(`/api/exportar/empresas/${empresaId}/debitos.${fmt}?${qs()}`, `debitos-${empresaId}.${fmt}`); }
    catch (x) { setErr(x instanceof ApiError ? x.message : "Não foi possível gerar o arquivo."); }
    finally { setBaixando(""); }
  }
  const limpar = () => { setSit("todas"); setDe(""); setAte(""); setOrdem("asc"); };
  const filtrado = sit !== "todas" || !!de || !!ate;
  const s = r?.resumo;

  return (
    <div>
      <h2>Relatório de Débitos</h2>
      <p className="muted">Todas as cobranças da empresa, organizadas por data de vencimento. Os totais abaixo acompanham os filtros escolhidos.</p>
      {err && <p role="alert" className="error">{err}</p>}

      <div className="fin-cards">
        <div className="fin-card"><span className="muted">Total de débitos</span><strong>{brl(s?.total_debitos_centavos)}</strong><span className="muted">{s?.lancamentos ?? 0} lançamento(s)</span></div>
        <div className="fin-card" style={{ borderTopColor: "#2f6b3f" }}><span className="muted">Total pago</span><strong>{brl(s?.total_pago_centavos)}</strong></div>
        <div className="fin-card" style={{ borderTopColor: "#84662f" }}><span className="muted">Saldo pendente</span><strong>{brl(s?.saldo_pendente_centavos)}</strong><span className="muted">em aberto + vencido</span></div>
        <div className="fin-card" style={{ borderTopColor: "#a33b2d" }}><span className="muted">Vencidos</span><strong>{s?.vencidos_qtd ?? 0}</strong><span className="muted">{brl(s?.vencidos_centavos)}</span></div>
      </div>

      <div className="row" style={{ alignItems: "flex-end", gap: 12, flexWrap: "wrap" }}>
        <div><span className="muted" id="lbl-sit">Situação</span>
          <div className="chips" role="group" aria-labelledby="lbl-sit">
            {SITUACOES.map(([k, t]) => <button key={k} type="button" className={"chip" + (sit === k ? " ativo" : "")} aria-pressed={sit === k} onClick={() => setSit(k)}>{t}</button>)}
          </div></div>
        <label>Vencimento de<input type="date" value={de} onChange={(e) => setDe(e.target.value)} /></label>
        <label>até<input type="date" value={ate} onChange={(e) => setAte(e.target.value)} /></label>
        <label>Ordem<select value={ordem} onChange={(e) => setOrdem(e.target.value)}>
          <option value="asc">Mais antigas primeiro</option><option value="desc">Mais novas primeiro</option></select></label>
        {filtrado && <button type="button" className="btn btn-outline" onClick={limpar}>Limpar filtros</button>}
      </div>

      <div className="row" style={{ margin: "12px 0", gap: 8 }}>
        <button type="button" className="btn btn-outline" disabled={!!baixando || !r?.itens.length} onClick={() => void exportar("pdf")}>{baixando === "pdf" ? "Gerando PDF…" : "Exportar PDF"}</button>
        <button type="button" className="btn btn-outline" disabled={!!baixando || !r?.itens.length} onClick={() => void exportar("xlsx")}>{baixando === "xlsx" ? "Gerando Excel…" : "Exportar Excel"}</button>
      </div>

      {!r ? <p className="muted">Carregando…</p> : r.itens.length === 0 ? (
        <p className="muted">{filtrado ? "Nenhum lançamento encontrado para estes filtros." : "Esta empresa ainda não tem cobranças registradas."}</p>
      ) : (
        <div className="table-wrap"><table className="tabela">
          <thead><tr><th>Descrição</th><th>Valor</th><th>Vencimento</th><th>Pagamento</th><th>Situação</th></tr></thead>
          <tbody>{r.itens.map((i) => (
            <tr key={i.asaas_id}>
              <td>{i.descricao || "—"}{i.numero_parcela ? <span className="muted"> (parcela {i.numero_parcela})</span> : null}</td>
              <td>{brl(i.valor_centavos)}</td><td>{dataBr(i.vencimento)}</td><td>{i.data_pagamento ? dataBr(i.data_pagamento) : "—"}</td>
              <td><span className="badge" style={{ background: COR[i.situacao] }}>{i.situacao_rotulo}</span></td>
            </tr>))}</tbody>
        </table></div>
      )}
      {!!s?.estornadas_ignoradas && <p className="muted">{s.estornadas_ignoradas} cobrança(s) estornada(s) não entram nos valores. Cobranças canceladas também ficam de fora.</p>}
    </div>
  );
}
