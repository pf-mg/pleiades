/**
 * A marca do PLEIADES dentro do app: o aglomerado das Sete Irmãs.
 *
 * Até aqui o rail mostrava a letra "P" — herança do template compartilhado, e a única
 * peça da interface que não dizia nada sobre o produto. O asterismo já era a marca:
 * está em `build/icon.svg` desde o começo. Isto o traz para dentro da janela.
 *
 * As posições e as magnitudes relativas são as MESMAS do ícone (viewBox 1024,
 * reescalado para 24), para que o ícone do dock e o glifo do rail sejam
 * reconhecidamente a mesma constelação. As estrelas viram círculos porque a estrela
 * de quatro pontas do ícone vira borrão abaixo de ~64px.
 */

/** Estrela: posição no viewBox de 24 e raio, derivados da escala de cada irmã no ícone. */
const SISTERS = [
  { cx: 12.0, cy: 10.6, r: 1.5 }, // Alcyone — a mais brilhante
  { cx: 16.1, cy: 8.2, r: 1.0 },
  { cx: 7.8, cy: 8.7, r: 0.92 },
  { cx: 10.2, cy: 15.0, r: 0.86 },
  { cx: 17.4, cy: 12.7, r: 0.68 },
  { cx: 6.9, cy: 13.1, r: 0.6 },
  { cx: 15.0, cy: 16.2, r: 0.52 },
] as const;

/** Linhas do asterismo, por índice em SISTERS — as mesmas seis do ícone. */
const LINKS = [
  [0, 2],
  [0, 1],
  [0, 3],
  [3, 6],
  [1, 4],
  [2, 5],
] as const;

export function BrandMark({ size = 20 }: { size?: number }): JSX.Element {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      aria-hidden="true"
      focusable="false"
    >
      <g stroke="currentColor" strokeOpacity="0.4" strokeWidth="0.8" strokeLinecap="round">
        {LINKS.map(([a, b]) => (
          <line key={`${a}-${b}`} x1={SISTERS[a].cx} y1={SISTERS[a].cy} x2={SISTERS[b].cx} y2={SISTERS[b].cy} />
        ))}
      </g>
      <g fill="currentColor">
        {SISTERS.map((s) => (
          <circle key={`${s.cx}-${s.cy}`} cx={s.cx} cy={s.cy} r={s.r} />
        ))}
      </g>
    </svg>
  );
}
