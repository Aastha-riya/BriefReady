export const COLORS = ["#34d399", "#fbbf24", "#f87171", "#64748b"];
type Item = { label: string; value: number };

export function Donut({ items }: { items: Item[] }) {
  const total = items.reduce((n, i) => n + i.value, 0);
  let at = 0;
  const stops = items.map((item, i) => `${COLORS[i]} ${at}% ${(at += total ? (item.value / total) * 100 : 0)}%`);
  return (
    <div className="donut-wrap">
      <div className="donut" style={{ background: total ? `conic-gradient(${stops.join(",")})` : "var(--line)" }}><b>{total}</b></div>
      <ul className="list">{items.map((item, i) => <li key={item.label}><i style={{ background: COLORS[i] }} />{item.label}: {item.value}</li>)}</ul>
    </div>
  );
}

export function Bars({ items }: { items: Item[] }) {
  const max = Math.max(1, ...items.map((i) => i.value));
  return <>{items.map((i) => (
    <div className="bar" key={i.label}><span>{i.label}</span><div><em style={{ width: `${(i.value / max) * 100}%` }} /></div><b>{i.value}</b></div>
  ))}</>;
}

export function Trend({ points }: { points: Item[] }) {
  const x = (i: number) => (points.length < 2 ? 150 : 15 + (i * 270) / (points.length - 1));
  const y = (v: number) => 100 - v * 0.85;
  return (
    <svg className="trend" viewBox="0 0 300 120" role="img" aria-label={points.map((p) => `${p.label} ${p.value}%`).join(", ")}>
      <polyline points={points.map((p, i) => `${x(i)},${y(p.value)}`).join(" ")} />
      {points.map((p, i) => <g key={p.label}><circle cx={x(i)} cy={y(p.value)} r="4" /><text x={x(i)} y="115">{p.label}</text></g>)}
    </svg>
  );
}
