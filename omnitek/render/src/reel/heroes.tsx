import React from 'react';
import {Icon} from '../motion/icons';

// Drawn, animated objects for common tech things (instead of an icon in a
// circle), plus a glossy 3D tile for everything else. Each drawing is an
// SVG in a 200x200 box with its own little motion, so the stage is never
// static even when nothing moves.

const shade = (hex: string, k: number) => {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex || '');
  if (!m) return hex;
  const n = parseInt(m[1], 16);
  const ch = (s: number) => Math.max(0, Math.min(255, Math.round(((n >> s) & 255) * k)));
  return `rgb(${ch(16)},${ch(8)},${ch(0)})`;
};

type HP = {f: number; c: string; size: number};

const Chip: React.FC<HP> = ({f, c, size}) => (
  <svg viewBox="0 0 200 200" width={size} height={size}>
    <defs>
      <linearGradient id="chipBody" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor="#2b3245" /><stop offset="1" stopColor="#11151f" /></linearGradient>
    </defs>
    {Array.from({length: 7}).map((_, i) => (
      <g key={i} fill="#c9a24a">
        <rect x={42 + i * 19} y={14} width={8} height={22} rx={2} /><rect x={42 + i * 19} y={164} width={8} height={22} rx={2} />
        <rect x={14} y={42 + i * 19} width={22} height={8} rx={2} /><rect x={164} y={42 + i * 19} width={22} height={8} rx={2} />
      </g>
    ))}
    <rect x={32} y={32} width={136} height={136} rx={16} fill="url(#chipBody)" stroke={c} strokeWidth={4} />
    {Array.from({length: 16}).map((_, i) => {
      const x = i % 4, y = Math.floor(i / 4);
      const on = (Math.sin(f / 5 - (x + y) * 0.9) + 1) / 2;
      return <rect key={i} x={56 + x * 23} y={56 + y * 23} width={18} height={18} rx={4} fill={c} opacity={0.2 + on * 0.8} />;
    })}
    <rect x={32} y={32} width={136} height={30} rx={16} fill="#fff" opacity={0.06} />
  </svg>
);

const MemoryStick: React.FC<HP> = ({f, c, size}) => (
  <svg viewBox="0 0 200 200" width={size} height={size}>
    <rect x={10} y={62} width={180} height={78} rx={8} fill={shade(c, 0.45)} stroke={c} strokeWidth={3} />
    {Array.from({length: 4}).map((_, i) => {
      const busy = (Math.sin(f / 3 + i * 1.7) + 1) / 2;
      return (
        <g key={i}>
          <rect x={22 + i * 42} y={74} width={34} height={44} rx={4} fill="#151a24" />
          <rect x={26 + i * 42} y={78} width={26} height={6} rx={2} fill={c} opacity={0.3 + busy * 0.7} />
        </g>
      );
    })}
    {Array.from({length: 18}).map((_, i) => <rect key={i} x={16 + i * 9.6} y={128} width={6} height={12} fill="#d9b04c" />)}
    <path d="M96 140 v-8 h8 v8" fill="#0b0f18" />
  </svg>
);

const Server: React.FC<HP> = ({f, c, size}) => (
  <svg viewBox="0 0 200 200" width={size} height={size}>
    <rect x={40} y={14} width={120} height={174} rx={12} fill="#161b27" stroke={c} strokeWidth={4} />
    {[0, 1, 2, 3].map((u) => (
      <g key={u}>
        <rect x={52} y={28 + u * 40} width={96} height={30} rx={6} fill="#202838" />
        {[0, 1, 2].map((k) => <circle key={k} cx={64 + k * 14} cy={43 + u * 40} r={4.5}
                                     fill={(Math.floor(f / 4) + u * 3 + k * 5) % 7 < 3 ? c : '#3a4256'} />)}
        {[0, 1, 2, 3].map((k) => <rect key={k} x={110 + k * 8} y={34 + u * 40} width={4} height={18} rx={2} fill="#3a4256" />)}
      </g>
    ))}
  </svg>
);

const Doc: React.FC<HP> = ({f, c, size}) => {
  const typed = (f % 120) / 120;
  return (
    <svg viewBox="0 0 200 200" width={size} height={size}>
      <path d="M46 14 H128 L160 46 V186 H46 Z" fill="#f4f6fb" />
      <path d="M128 14 V46 H160" fill="#d6dbe7" />
      {Array.from({length: 7}).map((_, i) => {
        const w = Math.max(0, Math.min(1, typed * 7 - i)) * (i % 3 === 2 ? 60 : 92);
        return <rect key={i} x={62} y={62 + i * 16} width={w} height={8} rx={4} fill={i === 0 ? c : '#8b93a7'} />;
      })}
      <rect x={62 + Math.max(0, Math.min(1, typed * 7 - Math.floor(typed * 7))) * 92} y={60 + Math.min(6, Math.floor(typed * 7)) * 16}
            width={4} height={12} fill={c} opacity={f % 16 < 8 ? 1 : 0} />
    </svg>
  );
};

const Hourglass: React.FC<HP> = ({f, c, size}) => {
  const t = (f % 150) / 150;
  return (
    <svg viewBox="0 0 200 200" width={size} height={size}>
      <rect x={48} y={14} width={104} height={14} rx={6} fill={c} /><rect x={48} y={172} width={104} height={14} rx={6} fill={c} />
      <path d="M62 28 C62 82, 96 88, 96 100 C96 112, 62 118, 62 172 H138 C138 118, 104 112, 104 100 C104 88, 138 82, 138 28 Z"
            fill="rgba(255,255,255,0.12)" stroke="#e8ecf5" strokeWidth={4} />
      <path d={`M${70 + t * 22} ${36 + t * 50} H${130 - t * 22} L100 ${94}Z`} fill="#ffd166" />
      <path d={`M${100 - 34 * t} 166 Q100 ${166 - 52 * t} ${100 + 34 * t} 166Z`} fill="#ffd166" />
      <rect x={98.5} y={96} width={3} height={70 - 44 * t} fill="#ffd166" opacity={0.9} />
    </svg>
  );
};

const Database: React.FC<HP> = ({f, c, size}) => (
  <svg viewBox="0 0 200 200" width={size} height={size}>
    {[2, 1, 0].map((i) => (
      <g key={i}>
        <path d={`M40 ${56 + i * 44} v34 a60 18 0 0 0 120 0 v-34`} fill={shade(c, 0.5 + i * 0.12)} />
        <ellipse cx={100} cy={56 + i * 44} rx={60} ry={18} fill={shade(c, 0.85)} />
        <ellipse cx={100} cy={56 + i * 44} rx={60} ry={18} fill="none" stroke="#fff" strokeOpacity={0.3 + 0.5 * ((Math.sin(f / 8 - i) + 1) / 2)} strokeWidth={3} />
      </g>
    ))}
  </svg>
);

const Cloud: React.FC<HP> = ({f, c, size}) => (
  <svg viewBox="0 0 200 200" width={size} height={size}>
    {Array.from({length: 6}).map((_, i) => {
      const y = 120 + ((f * 1.6 + i * 23) % 70);
      return <text key={i} x={56 + i * 18} y={y} fontSize={16} fill={c} opacity={1 - (y - 120) / 70} fontFamily="monospace">{(i + Math.floor(f / 10)) % 2}</text>;
    })}
    <g transform={`translate(${Math.sin(f / 30) * 4} 0)`}>
      <path d="M50 120 a30 30 0 0 1 8-58 a42 42 0 0 1 80-6 a32 32 0 0 1 14 64 Z" fill="#eef3ff" />
      <path d="M50 120 a30 30 0 0 1 8-58 a42 42 0 0 1 80-6 a32 32 0 0 1 14 64 Z" fill={c} opacity={0.18} />
    </g>
  </svg>
);

const Globe: React.FC<HP> = ({f, c, size}) => (
  <svg viewBox="0 0 200 200" width={size} height={size}>
    <circle cx={100} cy={100} r={78} fill={shade(c, 0.35)} stroke={c} strokeWidth={4} />
    {[0, 1, 2].map((k) => {
      const w = Math.abs(Math.cos(f / 40 + (k * Math.PI) / 3)) * 78;
      return <ellipse key={k} cx={100} cy={100} rx={w} ry={78} fill="none" stroke={c} strokeOpacity={0.6} strokeWidth={3} />;
    })}
    {[-40, 0, 40].map((y) => <ellipse key={y} cx={100} cy={100 + y} rx={Math.sqrt(78 * 78 - y * y)} ry={10} fill="none" stroke={c} strokeOpacity={0.45} strokeWidth={3} />)}
    <circle cx={74} cy={70} r={22} fill="#fff" opacity={0.1} />
  </svg>
);

const Bolt: React.FC<HP> = ({f, c, size}) => {
  const flick = f % 23 < 2 ? 0.4 : 1;
  return (
    <svg viewBox="0 0 200 200" width={size} height={size}>
      <path d="M114 10 L44 112 H96 L80 190 L158 78 H104 Z" fill="#ffd166" opacity={flick} stroke="#fff3c4" strokeWidth={4} />
      <path d="M114 10 L44 112 H96 L80 190 L158 78 H104 Z" fill="none" stroke="#ffd166" strokeWidth={18} opacity={0.25 * flick} />
    </svg>
  );
};

const Orb: React.FC<HP & {icon: string}> = ({f, c, size, icon}) => (
  <div style={{position: 'relative', width: size, height: size}}>
    <div style={{position: 'absolute', inset: size * 0.08, borderRadius: '50%',
                 background: `radial-gradient(circle at 35% 30%, ${shade(c, 1.25)}, ${shade(c, 0.45)} 70%)`,
                 boxShadow: `0 0 ${size * 0.25}px ${c}88, inset 0 -${size * 0.06}px ${size * 0.12}px rgba(0,0,0,0.35)`}} />
    <div style={{position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center'}}>
      <Icon name={icon} size={size * 0.46} color="#ffffff" stroke={2} />
    </div>
    {Array.from({length: 5}).map((_, i) => {
      const a = f / 18 + (i * Math.PI * 2) / 5;
      return <div key={i} style={{position: 'absolute', left: size / 2 + Math.cos(a) * size * 0.48 - 6, top: size / 2 + Math.sin(a) * size * 0.2 - 6,
                                  width: 12, height: 12, borderRadius: 6, background: '#fff', opacity: Math.sin(a) > 0 ? 0.9 : 0.3}} />;
    })}
  </div>
);

// A rubbish bin with a lid that rattles now and then (things get thrown into it).
const Bin: React.FC<HP> = ({f, c, size}) => {
  const rattle = f % 90 < 8 ? Math.sin(f * 2.4) * 6 : 0;
  return (
    <svg viewBox="0 0 200 200" width={size} height={size}>
      <path d="M46 62 L154 62 L142 186 Q141 192 134 192 L66 192 Q59 192 58 186 Z" fill="#2b3245" stroke={c} strokeWidth={5} />
      {[0, 1, 2].map((i) => <rect key={i} x={76 + i * 20} y={82} width={10} height={92} rx={5} fill={c} opacity={0.35} />)}
      <g transform={`rotate(${rattle} 100 56)`}>
        <rect x={36} y={44} width={128} height={20} rx={8} fill={c} />
        <rect x={84} y={30} width={32} height={16} rx={6} fill="none" stroke={c} strokeWidth={6} />
      </g>
    </svg>
  );
};

const HEROES: Record<string, React.FC<HP>> = {
  'trash-2': Bin,
  cpu: Chip, 'circuit-board': Chip, 'memory-stick': MemoryStick, server: Server, 'hard-drive': Server,
  'file-text': Doc, files: Doc, newspaper: Doc, hourglass: Hourglass, database: Database, cloud: Cloud, globe: Globe,
  zap: Bolt, bolt: Bolt,
};
const ORBS = new Set(['brain', 'bot', 'sparkles', 'atom', 'lightbulb']);

export const hasHero = (icon: string) => Boolean(HEROES[icon]) || ORBS.has(icon);

// Objects drawn for this story (video/objects.py): {library name: svg}, handed down from the composition's props.
export const ObjectsContext = React.createContext<Record<string, string>>({});

// A drawing's moving parts (owner, 2026-12-08: a train's wheels all orbited one point; "no video should have this
// kind of bug, on any object"). video/objects.py measures every part and marks its own pivot, in the drawing's own
// coordinates, and each moves round exactly that point with a plain SVG transform:
//   data-spin="cx cy"            a wheel/fan/propeller: turns `turn` degrees round its own axle;
//   data-hinge="lid l|r hx hy"   a lid: swings up on its own back edge, by how far it's `open`;
//   data-hinge="door l|r hx hy"  a door: folds away towards its own hinge side.
// Screens and lights (by name) only glow, which moves nothing.
const GLOWS = /(^|[-_])(screen|display|monitor|light|lights|lamp|led|bulb|window|windows|glow)s?([-_\d]|$)/i;

const hinged = (kind: string, side: string, hx: string, hy: string, open: number) => {
  const s = side === 'r' ? 1 : -1;
  if (kind === 'lid') return `transform="rotate(${(s * 70 * open).toFixed(2)} ${hx} ${hy})"`;
  const k = 1 - 0.82 * open;                          // a door seen swinging away: narrower, sheared a touch
  return `transform="translate(${hx} ${hy}) skewY(${(-s * 10 * open).toFixed(2)}) scale(${k.toFixed(3)} 1) translate(${-Number(hx)} ${-Number(hy)})"`;
};

export const withParts = (svg: string, open: number, f: number, turn: number) =>
  svg
    .replace(/<g id="([^"]+)"/g, (whole, id) =>
      GLOWS.test(id) && open > 0
        ? `<g id="${id}" style="filter:brightness(${(1 + open * (1 + 0.3 * Math.sin(f / 4))).toFixed(3)}) drop-shadow(0 0 ${(12 * open).toFixed(1)}px #fff6c8)"`
        : whole)
    .replace(/data-spin="(-?[\d.]+) (-?[\d.]+)"/g, (_, cx, cy) => `transform="rotate(${turn.toFixed(2)} ${cx} ${cy})"`)
    .replace(/data-hinge="(lid|door) ([lr]) (-?[\d.]+) (-?[\d.]+)"/g, (_, kind, side, hx, hy) => hinged(kind, side, hx, hy, open));

// A drawn object, alive: it breathes, tilts a little and catches the light, like the hand-made heroes.
const DrawnObject: React.FC<{svg: string; size: number; f: number; open?: number; turn?: number}> = ({svg, size, f, open = 0, turn = 0}) => {
  const html = withParts(svg, open, f, turn).replace('<svg ', '<svg width="100%" height="100%" ');
  const breathe = 1 + Math.sin(f / 16) * 0.025;
  return (
    <div style={{width: size, height: size, transform: `rotate(${Math.sin(f / 37) * 3}deg) scale(${breathe}, ${2 - breathe})`,
                 transformOrigin: '50% 85%', filter: `drop-shadow(0 ${size * 0.06}px ${size * 0.08}px rgba(0,0,0,0.45))`}}
         dangerouslySetInnerHTML={{__html: html}} />
  );
};

// The thing itself: an object drawn for this story ("obj:<name>|<fallback icon>"), else a hand-made drawing if we
// have one, else a glossy tile with the icon.
export const Thing: React.FC<{icon: string; color: string; size: number; f: number; open?: number; turn?: number}> = ({icon: asked, color, size, f, open = 0, turn = 0}) => {
  const drawn = React.useContext(ObjectsContext);
  let icon = String(asked || 'sparkles');
  if (icon.startsWith('obj:')) {
    const [name, fallback] = icon.slice(4).split('|');
    if (drawn[name]) return <DrawnObject svg={drawn[name]} size={size} f={f} open={open} turn={turn} />;
    icon = fallback || 'sparkles';
  }
  const H = HEROES[icon];
  if (H) return <div style={{filter: `drop-shadow(0 ${size * 0.08}px ${size * 0.1}px rgba(0,0,0,0.45))`}}><H f={f} c={color} size={size} /></div>;
  if (ORBS.has(icon)) return <Orb f={f} c={color} size={size} icon={icon} />;
  const tilt = Math.sin(f / 40) * 7;
  return (
    <div style={{width: size, height: size, perspective: 600}}>
      <div style={{width: '100%', height: '100%', borderRadius: size * 0.26, transform: `rotateY(${tilt}deg) rotateX(${tilt * 0.4}deg)`,
                   background: `linear-gradient(150deg, ${shade(color, 1.2)}, ${shade(color, 0.55)})`,
                   boxShadow: `0 ${size * 0.1}px ${size * 0.18}px rgba(0,0,0,0.45), inset 0 ${size * 0.04}px 0 rgba(255,255,255,0.35), inset 0 -${size * 0.05}px 0 rgba(0,0,0,0.25)`,
                   display: 'flex', alignItems: 'center', justifyContent: 'center', position: 'relative', overflow: 'hidden'}}>
        <div style={{position: 'absolute', left: '-30%', top: '-60%', width: '160%', height: '90%', borderRadius: '50%', background: 'rgba(255,255,255,0.16)'}} />
        <Icon name={icon} size={size * 0.52} color="#ffffff" stroke={2.1} />
      </div>
    </div>
  );
};

// Colours for things on stage, handed out in turn: the brand cyan, the episode's second colour, then a
// set of extras chosen to sit well together. Extras too close in hue to the first two are skipped, so
// neighbours never look alike. Green and red are left out: they mean right and wrong (theme good/bad).
export const PALETTE_EXTRA = ['#9b8cff', '#ff7a8a', '#ffc94d', '#5aa9ff', '#ff9f6b', '#c792ff'];

const hue = (hex: string) => {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex || '');
  if (!m) return 0;
  const n = parseInt(m[1], 16);
  const r = ((n >> 16) & 255) / 255, g = ((n >> 8) & 255) / 255, b = (n & 255) / 255;
  const max = Math.max(r, g, b), min = Math.min(r, g, b), d = max - min;
  if (!d) return 0;
  const h = max === r ? ((g - b) / d) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return (h * 60 + 360) % 360;
};
const near = (a: string, b: string) => {
  const d = Math.abs(hue(a) - hue(b));
  return Math.min(d, 360 - d) < 32;
};

export const paletteFor = (accent: string, accent2: string) =>
  [accent, accent2, ...PALETTE_EXTRA.filter((c) => !near(c, accent) && !near(c, accent2))];

export const colorFor = (id: string, accent: string, accent2: string, tone?: number) => {
  const all = paletteFor(accent, accent2);
  if (typeof tone === 'number') return all[tone % all.length];          // stage.py hands out colours in turn
  const h = [...String(id)].reduce((a, ch) => (a * 31 + ch.charCodeAt(0)) >>> 0, 11);
  return all[h % all.length];
};
export {shade};
