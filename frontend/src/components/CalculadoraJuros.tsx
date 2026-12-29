import { useEffect, useState } from "react";
import { calcular, type TipoJuros, type TipoMulta } from "../lib-calculadora";
import { brl } from "../lib-financeiro";

const VAZIO = { valor: "", inicio: "", fim: "", juros: "", tipoJuros: "mes" as TipoJuros, multa: "", tipoMulta: "percentual" as TipoMulta };

/** Sidebar que abre e fecha, por cima da tela da empresa (não bloqueia o resto: dá para preencher o boleto com ela aberta). */
export default function CalculadoraJuros() {
  const [aberta, setAberta] = useState(false);
  const [c, setC] = useState(VAZIO);
  const campo = (k: keyof typeof VAZIO) => (e: { target: { value: string } }) => setC((a) => ({ ...a, [k]: e.target.value }));
  const r = calcular(c);

  useEffect(() => {
    if (!aberta) return;
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setAberta(false); };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [aberta]);

  return (
    <>
      {!aberta && <button type="button" className="calc-abrir" aria-expanded={false} aria-controls="calculadora-juros" onClick={() => setAberta(true)}>Calculadora de juros</button>}
      <aside id="calculadora-juros" className={"calc-painel" + (aberta ? " aberta" : "")} aria-label="Calculadora de juros">
        <header className="calc-topo">
          <h2>Calculadora de juros</h2>
          <button type="button" className="btn btn-ghost" onClick={() => setAberta(false)}>Fechar</button>
        </header>
        <div className="calc-corpo">
          <label>Valor original (R$)<input inputMode="decimal" value={c.valor} onChange={campo("valor")} placeholder="1.250,00" /></label>
          <div className="calc-par">
            <label>Data inicial<input type="date" value={c.inicio} onChange={campo("inicio")} /></label>
            <label>Data final<input type="date" value={c.fim} onChange={campo("fim")} /></label>
          </div>
          <div className="calc-par">
            <label>Juros<input inputMode="decimal" value={c.juros} onChange={campo("juros")} placeholder="opcional" /></label>
            <label>Tipo dos juros<select value={c.tipoJuros} onChange={campo("tipoJuros")}>
              <option value="mes">% ao mês</option><option value="dia">% ao dia</option><option value="valor">Valor (R$)</option></select></label>
          </div>
          <div className="calc-par">
            <label>Multa<input inputMode="decimal" value={c.multa} onChange={campo("multa")} placeholder="opcional" /></label>
            <label>Tipo da multa<select value={c.tipoMulta} onChange={campo("tipoMulta")}>
              <option value="percentual">Percentual (%)</option><option value="valor">Valor (R$)</option></select></label>
          </div>
          {r.avisos.length > 0 && <div className="aviso" role="status">{r.avisos.map((a) => <div key={a}>{a}</div>)}</div>}
          <dl className="calc-resultado" aria-live="polite">
            <dt>Dias no período</dt><dd>{r.dias !== null && r.dias >= 0 ? r.dias : "—"}</dd>
            <dt>Juros</dt><dd>{brl(r.juros)}</dd>
            <dt>Multa</dt><dd>{brl(r.multa)}</dd>
            <dt className="destaque">Juros + multa</dt><dd className="destaque">{brl(r.encargos)}</dd>
            <dt className="total">Total atualizado</dt><dd className="total">{brl(r.total)}</dd>
          </dl>
          <button type="button" className="btn btn-outline" onClick={() => setC(VAZIO)}>Limpar</button>
          <p className="muted small">Juros simples, proporcional aos dias (mês de 30 dias). A calculadora não altera nenhuma cobrança.</p>
        </div>
      </aside>
    </>
  );
}
