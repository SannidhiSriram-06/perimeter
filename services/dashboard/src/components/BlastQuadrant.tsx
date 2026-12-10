// The blast-radius quadrant from the design's review panel: the alerting service sits in the corner, every other
// affected service sits on a ring by how many hops away it is, and the suspected root cause is joined in signal orange.

const SIZE = 300;
const RINGS = [75, 150, 225];

interface Props {
  services: string[];
  /** The service that fired the alert, if known. Drawn as the corner dot. */
  origin?: string | null;
  root?: string;
  /** Suggested cascade, root first and the alerting service last. */
  path?: string[];
}

function hops(name: string, path: string[], fallback: number): number {
  const index = path.indexOf(name);
  if (index < 0) return fallback;
  return Math.max(1, Math.min(RINGS.length, path.length - 1 - index));
}

export default function BlastQuadrant({ services, origin, root, path = [] }: Readonly<Props>) {
  const others = services.filter((s) => s !== origin);
  const step = 90 / Math.max(others.length, 1);
  const points = others.map((name, i) => {
    const angle = ((180 + step * (i + 0.5)) * Math.PI) / 180;
    const r = RINGS[hops(name, path, (i % 2) + 1) - 1];
    return { name, x: SIZE + r * Math.cos(angle), y: SIZE + r * Math.sin(angle), angle };
  });
  const rootPoint = points.find((p) => p.name === root);
  const label = `Blast radius: ${services.length} services${root ? `, suspected root cause ${root}` : ''}`;

  return (
    <svg viewBox={`0 0 ${SIZE} ${SIZE}`} width="100%" role="img" aria-label={label} style={{ display: 'block', maxWidth: SIZE, margin: '0 auto' }}>
      {[...RINGS, 294].map((r) => (
        <path key={r} d={`M${SIZE - r} ${SIZE}A${r} ${r} 0 0 1 ${SIZE} ${SIZE - r}`} fill="none" stroke="var(--ink)" strokeWidth="1" />
      ))}
      {points.map((p) => (
        <line
          key={`spoke-${p.name}`}
          x1={SIZE}
          y1={SIZE}
          x2={SIZE + 294 * Math.cos(p.angle)}
          y2={SIZE + 294 * Math.sin(p.angle)}
          stroke="var(--ink)"
          strokeWidth="1"
          opacity=".35"
        />
      ))}
      {points.map((p) => (
        <rect key={p.name} x={p.x - 4} y={p.y - 4} width="8" height="8" fill="var(--page)" stroke="var(--ink)" strokeWidth="1.2" />
      ))}
      {rootPoint && (
        <>
          <line x1={SIZE} y1={SIZE} x2={rootPoint.x} y2={rootPoint.y} stroke="var(--signal)" strokeWidth="2" />
          <circle cx={rootPoint.x} cy={rootPoint.y} r="6" fill="var(--signal)" />
        </>
      )}
      <circle cx={SIZE} cy={SIZE} r="9" fill="var(--ink)" />
    </svg>
  );
}
