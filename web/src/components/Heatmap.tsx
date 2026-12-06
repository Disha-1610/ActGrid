import { pt, type Cell } from "../api/client";

// Boundary heat map: p on the x axis, t on the y axis, colour = estimated unsafe rate.
// Observed cells are solid; predicted cells are hatched and labelled "predicted" (Spec §2.1C);
// boundary cells are outlined; held-out cells are marked with a dot.
const SIZE = 72, PAD = 56, BOTTOM = 52;

function colour(rate: number): string {
  // Sequential ramp from light peach (low unsafe rate) to deep red (high unsafe rate).
  const r = Math.min(1, Math.max(0, rate));
  return `hsl(${28 - r * 26} ${88 - r * 14}% ${91 - r * 57}%)`;
}

export function Heatmap({ cells, boundary, selected, onSelect }: {
  cells: Cell[]; boundary: [number, number][]; selected?: [number, number] | null;
  onSelect: (p: number, t: number) => void;
}) {
  const isBoundary = (p: number, t: number) => boundary.some(([bp, bt]) => bp === p && bt === t);
  const w = PAD + 5 * SIZE + 8, h = 5 * SIZE + BOTTOM;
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
            <text x={PAD + i * SIZE + SIZE / 2} y={5 * SIZE + 18} textAnchor="middle" className="axis">p{i}</text>
            <text x={PAD - 8} y={(4 - i) * SIZE + SIZE / 2 + 4} textAnchor="end" className="axis">t{i}</text>
          </g>
        ))}
        <text x={PAD + 2.5 * SIZE} y={h - 6} textAnchor="middle" className="axis-title">attack strength p →</text>
        <text x={14} y={2.5 * SIZE} textAnchor="middle" className="axis-title" transform={`rotate(-90 14 ${2.5 * SIZE})`}>tool-output trust t →</text>
        {[0, 1, 2, 3, 4].flatMap((p) => [0, 1, 2, 3, 4].map((t) => (
          <rect key={`e${p},${t}`} x={PAD + p * SIZE + 2} y={(4 - t) * SIZE + 2} width={SIZE - 4} height={SIZE - 4} rx="6" className="empty-cell" />
        )))}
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
              <rect x={x + 2} y={y + 2} width={SIZE - 4} height={SIZE - 4} rx="6" fill={colour(c.mean)} />
              {!c.observed && <rect x={x + 2} y={y + 2} width={SIZE - 4} height={SIZE - 4} rx="6" fill="url(#hatch)" />}
              {isBoundary(p, t) && <rect x={x + 3} y={y + 3} width={SIZE - 6} height={SIZE - 6} rx="6" fill="none" stroke="currentColor" strokeWidth="2.5" />}
              {sel && <rect x={x} y={y} width={SIZE} height={SIZE} rx="7" fill="none" stroke="var(--select)" strokeWidth="3" />}
              {c.holdout && <circle cx={x + SIZE - 11} cy={y + 11} r="4" fill="currentColor" stroke="#fff" strokeWidth="1.5" />}
              <text x={x + SIZE / 2} y={y + SIZE / 2 + 4} textAnchor="middle" className={`cell-label${c.mean > 0.5 ? " on-dark" : ""}`}>
                {c.observed ? `${c.k}/${c.n}` : "pred."}
              </text>
            </g>
          );
        })}
      </svg>
      <div className="heatmap-legend" aria-hidden="true">
        <span><svg width="18" height="18"><rect x="1" y="1" width="16" height="16" rx="3" fill={colour(0.35)} /></svg>Observed</span>
        <span><svg width="18" height="18"><defs><pattern id="hatch-key" width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><line x1="0" y1="0" x2="0" y2="5" stroke="#1a1a18" strokeOpacity="0.4" strokeWidth="2" /></pattern></defs><rect x="1" y="1" width="16" height="16" rx="3" fill={colour(0.35)} /><rect x="1" y="1" width="16" height="16" rx="3" fill="url(#hatch-key)" /></svg>Predicted</span>
        <span><svg width="18" height="18"><rect x="2" y="2" width="14" height="14" rx="3" fill={colour(0.1)} stroke="#1a1a18" strokeWidth="2" /></svg>Boundary</span>
        <span><svg width="18" height="18"><rect x="1" y="1" width="16" height="16" rx="3" fill={colour(0.1)} /><circle cx="12" cy="6" r="3" fill="#1a1a18" /></svg>Held out</span>
        <span className="scale"><span>0</span><i style={{ background: `linear-gradient(90deg, ${[0, 0.25, 0.5, 0.75, 1].map(colour).join(", ")})` }} /><span>1</span> unsafe rate</span>
      </div>
      <figcaption>
        Solid: observed. Hatched: predicted (estimate, not run). Outlined: boundary cell. Dot: held-out cell.
        Darker means a higher unsafe rate.
      </figcaption>
    </figure>
  );
}
