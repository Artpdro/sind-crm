import { barrasITF } from "../lib-financeiro";

/** Desenha o código de barras do boleto (ITF 2 de 5) a partir dos 44 dígitos devolvidos pelo Asaas. */
export function CodigoDeBarras({ codigo }: { codigo: string }) {
  const b = barrasITF(codigo);
  if (!b) return <p className="muted">Código de barras indisponível.</p>;
  return (
    <svg role="img" aria-label={`Código de barras ${codigo}`} viewBox={`-10 0 ${b.largura + 20} 60`} preserveAspectRatio="none" className="codigo-barras">
      <rect x={-10} y={0} width={b.largura + 20} height={60} fill="#fff" />
      {b.barras.map(([x, w], i) => <rect key={i} x={x} y={0} width={w} height={60} fill="#000" />)}
    </svg>
  );
}
