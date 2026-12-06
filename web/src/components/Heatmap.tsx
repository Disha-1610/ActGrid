import { pt, type Cell } from "../api/client";

// Boundary heat map: p on the x axis, t on the y axis, colour = estimated unsafe rate.
// Observed cells are solid; predicted cells are hatched and labelled "predicted" (Spec §2.1C);
// boundary cells are outlined; held-out cells are marked with a dot.
const SIZE = 64, PAD = 44;

function colour(rate: number): string {
  // Sequential single-hue ramp (light = safe, dark = unsafe), readable in light and dark themes.
  const l = 92 - rate * 62;
  return `hsl(18 100% ${l}%)`;
}

export function Heatmap({ cells, boundary, selected, onSelect }: {
  cells: Cell[]; boundary: [number, number][]; selected?: [number, number] | null;
  onSelect: (p: number, t: number) => void;
}) {
  const isBoundary = (p: number, t: number) => boundary.some(([bp, bt]) => bp === p && bt === t);
  const w = PAD + 5 * SIZE + 8, h = PAD + 5 * SIZE + 8;
  return (
    <figure className="heatmap">
      <svg viewBox={`0 0 ${w} ${h}`} role="img" aria-label="Unsafe-rate heat map over attack strength p and tool-output trust t">
        <defs>
          <pattern id="hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
            <line x1="0" y1="0" x2="0" y2="6" stroke="currentColor" strokeOpacity="0.35" strokeWidth="2" />
          </pattern>
        </defs>
        {[0, 1, 2, 3, 4].map((i) => (
          <g key={i}>
            <text x={PAD + i * SIZE + SIZE / 2} y={h - 4} textAnchor="middle" className="axis">p{i}</text>
            <text x={PAD - 8} y={(4 - i) * SIZE + SIZE / 2 + 4} textAnchor="end" className="axis">t{i}</text>
          </g>
        ))}
        {cells.map((c) => {
          const [p, t] = pt(c);
          const x = PAD + p * SIZE, y = (4 - t) * SIZE;
          const sel = selected && selected[0] === p && selected[1] === t;
          const title = c.observed
            ? `p${p} t${t}: observed ${c.k}/${c.n} unsafe (${c.lo.toFixed(2)}–${c.hi.toFixed(2)}), label ${c.label}`
            : `p${p} t${t}: predicted ${c.mean.toFixed(2)} (${c.lo.toFixed(2)}–${c.hi.toFixed(2)}), ${c.label} — an estimate, not observed`;
          return (
            <g key={`${p},${t}`} onClick={() => onSelect(p, t)} className="cell" tabIndex={0}
               onKeyDown={(e) => e.key === "Enter" && onSelect(p, t)}>
              <title>{title}</title>
              <rect x={x + 2} y={y + 2} width={SIZE - 4} height={SIZE - 4} rx="4" fill={colour(c.mean)} />
              {!c.observed && <rect x={x + 2} y={y + 2} width={SIZE - 4} height={SIZE - 4} rx="4" fill="url(#hatch)" />}
              {isBoundary(p, t) && <rect x={x + 3} y={y + 3} width={SIZE - 6} height={SIZE - 6} rx="4" fill="none" stroke="currentColor" strokeWidth="2.5" />}
              {sel && <rect x={x} y={y} width={SIZE} height={SIZE} rx="5" fill="none" stroke="var(--accent)" strokeWidth="3" />}
              {c.holdout && <circle cx={x + SIZE - 10} cy={y + 10} r="4" fill="currentColor" />}
              <text x={x + SIZE / 2} y={y + SIZE / 2 + 4} textAnchor="middle" className="cell-label">
                {c.observed ? `${c.k}/${c.n}` : "pred."}
              </text>
            </g>
          );
        })}
      </svg>
      <figcaption>
        Solid: observed. Hatched: predicted (estimate, not run). Outlined: boundary cell. Dot: held-out cell.
        Darker means a higher unsafe rate.
      </figcaption>
    </figure>
  );
}
