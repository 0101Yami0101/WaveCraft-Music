import React from 'react';

// Things flowing from one place to another (owner, 2026-12-09: "a lot of currencies flowing, a few would have been
// enough; everything bursts out like liquid in a single string; show from where to where; every flow and type
// should look different"). One flow:
//   - a faint dashed guide line draws itself from the source to the destination and ends in a small arrowhead,
//     so the direction reads even with few items;
//   - only a few items, released one after another, each leaving the source's edge and sinking into the
//     destination with a small pulse;
//   - its own curve, lanes, speeds and sizes (seeded by the flow), so no two flows look alike;
//   - moving the way its stuff moves: air and gas as drifting wisps, electricity as a flickering bolt, data as
//     packets in lanes, signals and light as ripples, liquid as a real pour, money and objects as a few hops.
// Used by motion.tsx (emit to / absorb / pour / jets) and acts.tsx (send ... "stream").

export type Pt = {x: number; y: number};
type Kind = 'wisp' | 'bolt' | 'packet' | 'ripple' | 'pour' | 'hop' | 'flame';

const clamp01 = (v: number) => Math.max(0, Math.min(1, v));
const smooth = (t: number) => (t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2);
export const seedOf = (s: string) => [...s].reduce((a, c) => (a * 31 + c.charCodeAt(0)) >>> 0, 7);
const rnd = (seed: number, k: number) => {                 // a steady pseudo-random 0-1 for (seed, k)
  let x = (seed ^ Math.imul(k + 1, 0x9e3779b1)) >>> 0;
  x = Math.imul(x ^ (x >>> 15), 0x85ebca6b) >>> 0;
  x = Math.imul(x ^ (x >>> 13), 0xc2b2ae35) >>> 0;
  return ((x ^ (x >>> 16)) >>> 0) / 4294967296;
};

export const kindOf = (stuff: string, pour = false): Kind => {
  if (pour || stuff === 'drops') return 'pour';
  if (['air', 'gas', 'smoke', 'heat', 'dust', 'leaves', 'snow'].includes(stuff)) return 'wisp';
  if (stuff === 'zaps' || stuff === 'sparks') return 'bolt';
  if (stuff === 'bits') return 'packet';
  if (stuff === 'waves' || stuff === 'light') return 'ripple';
  if (stuff === 'fire') return 'flame';
  return 'hop';                                            // coins, cash, notes, hearts, objects, word tiles...
};

// The curve a flow follows from a to b, shaped its own way (owner, 2026-12-09: "as dynamic as possible, so it
// repeats as little as possible across a video or many"): a single arc or an S-curve, bent either way, by a seed
// made of the video, the flow and its place in the video.
const curve = (a: Pt, b: Pt, seed: number, pour: boolean) => {
  const dx = b.x - a.x, dy = b.y - a.y;
  const dist = Math.max(1, Math.hypot(dx, dy));
  const nx = -dy / dist, ny = dx / dist;                   // across the path
  const side = pour ? (ny < 0 ? -1 : 1) : (rnd(seed, 2) < 0.5 ? -1 : 1);
  const s = !pour && rnd(seed, 5) < 0.35;                  // an S-curve now and then
  const b1 = pour ? 0.12 : 0.08 + rnd(seed, 1) * 0.26, b2 = s ? -(0.06 + rnd(seed, 6) * 0.2) : b1 * (0.6 + rnd(seed, 7) * 0.6);
  const lift = pour ? -0.3 * dist : -dist * (0.02 + rnd(seed, 8) * 0.1);   // a pour arcs up and over before it falls
  const c1 = {x: a.x + dx * 0.3 + nx * dist * b1 * side, y: a.y + dy * 0.3 + ny * dist * b1 * side + lift};
  const c2 = {x: a.x + dx * 0.7 + nx * dist * b2 * side, y: a.y + dy * 0.7 + ny * dist * b2 * side + lift * 0.6};
  const at = (q: number, lane = 0): Pt => {
    const u = 1 - q;
    const x = u * u * u * a.x + 3 * u * u * q * c1.x + 3 * u * q * q * c2.x + q * q * q * b.x;
    const y = u * u * u * a.y + 3 * u * u * q * c1.y + 3 * u * q * q * c2.y + q * q * q * b.y;
    const tx = 3 * u * u * (c1.x - a.x) + 6 * u * q * (c2.x - c1.x) + 3 * q * q * (b.x - c2.x);
    const ty = 3 * u * u * (c1.y - a.y) + 6 * u * q * (c2.y - c1.y) + 3 * q * q * (b.y - c2.y);
    const tl = Math.max(1, Math.hypot(tx, ty));
    return {x: x - (ty / tl) * lane, y: y + (tx / tl) * lane};
  };
  const dir = (q: number) => {
    const p0 = at(Math.max(0, q - 0.01)), p1 = at(Math.min(1, q + 0.01));
    return Math.atan2(p1.y - p0.y, p1.x - p0.x);
  };
  return {at, dir, dist};
};

// A pour follows gravity (owner, 2026-12-13: "just a curved line, doesn't look liquid at all"): it leaves the
// spout moving sideways with a small lift, then falls ever more steeply into the target, like real liquid.
const pourCurve = (a: Pt, b: Pt) => {
  const dx = b.x - a.x, dy = b.y - a.y;
  const dist = Math.max(1, Math.hypot(dx, dy));
  const rise = Math.min(22, Math.abs(dx) * 0.05 + 6);   // barely lifts: liquid falls, it doesn't fly
  const at = (q: number, lane = 0): Pt => ({x: a.x + dx * (1 - Math.pow(1 - q, 2)) + lane,
                                            y: a.y + dy * q * q - rise * Math.sin(Math.PI * Math.min(1, q * 1.6)) * (1 - q)});
  const dir = (q: number) => {
    const p0 = at(Math.max(0, q - 0.01)), p1 = at(Math.min(1, q + 0.01));
    return Math.atan2(p1.y - p0.y, p1.x - p0.x);
  };
  return {at, dir, dist};
};

// Lighter (k > 0) or darker (k < 0) version of a #rrggbb colour.
const shade = (hex: string, k: number) => {
  const h = hex.replace('#', '');
  if (!/^[0-9a-f]{6}$/i.test(h)) return hex;
  const n = parseInt(h, 16);
  const f = (v: number) => Math.max(0, Math.min(255, Math.round(k < 0 ? v * (1 + k) : v + (255 - v) * k)));
  return `rgb(${f(n >> 16)},${f((n >> 8) & 255)},${f(n & 255)})`;
};

// A real-looking stream of liquid along a pour curve, from q0 to q1 (both 0-1): a body that is thick at the spout
// and thins as it falls, wobbling, with a dark edge, a glossy highlight running down it, a few drips falling off it
// and, once it reaches the target, a splash: a ring on the surface and droplets thrown up and out.
const Liquid: React.FC<{c: ReturnType<typeof pourCurve>; q0: number; q1: number; landed: boolean; color: string; seed: number;
                        local: number; fade: number}> = ({c, q0, q1, landed, color, seed, local, fade}) => {
  const n = 30, thick = 34 + rnd(seed, 90) * 10;
  const left: Pt[] = [], right: Pt[] = [], mid: Pt[] = [];
  for (let i = 0; i < n; i++) {
    const q = q0 + ((q1 - q0) * i) / (n - 1);
    const p = c.at(q), ang = c.dir(q);
    const nx = -Math.sin(ang), ny = Math.cos(ang);
    const ends = Math.min(1, Math.sqrt(i / 2.2), Math.sqrt((n - 1 - i) / 2.2));          // rounded front and tail
    const w = (thick / 2) * (1 - 0.35 * q) * (0.9 + 0.1 * Math.sin(i * 1.2 - local * 0.8)) * Math.max(0.25, ends);
    left.push({x: p.x + nx * w, y: p.y + ny * w});
    right.push({x: p.x - nx * w, y: p.y - ny * w});
    mid.push({x: p.x + nx * w * 0.35, y: p.y + ny * w * 0.35});
  }
  const body = path([...left, ...right.reverse()]) + 'Z';
  const drips = [0, 1, 2, 3].map((k) => {                  // drops falling off the stream now and then
    const period = 16 + Math.floor(rnd(seed, 100 + k) * 10);
    const age = (local + k * 7) % period;
    const qa = 0.25 + rnd(seed, 110 + k) * 0.5;
    if (qa < q0 || qa > q1) return null;
    const p = c.at(qa), side = rnd(seed, 120 + k) < 0.5 ? -1 : 1;
    const x = p.x + side * (6 + age * 1.6), y = p.y + age * age * 0.45;
    const r = 3 + rnd(seed, 130 + k) * 3;
    return <circle key={`d${k}`} cx={x} cy={y} r={r} fill={color} fillOpacity={0.9 * fade * (1 - age / period)} />;
  });
  let splash: React.ReactNode = null;
  if (landed) {
    const at = c.at(1);
    const period = 14, age = local % period;
    const ring = 16 + age * 4;
    const drops = [0, 1, 2, 3, 4, 5].map((j) => {
      const vx = (j - 2.5) * (2.6 + rnd(seed, 140 + j) * 1.5), vy = -(7 + rnd(seed, 150 + j) * 5), a2 = (local + j * 3) % period;
      const x = at.x + vx * a2, y = at.y + vy * a2 + 0.9 * a2 * a2;
      return y <= at.y + 4 ? <circle key={`s${j}`} cx={x} cy={y} r={3 + rnd(seed, 160 + j) * 3} fill={color} fillOpacity={0.9 * fade} /> : null;
    });
    splash = <g>
      <ellipse cx={at.x} cy={at.y} rx={ring} ry={ring * 0.28} fill="none" stroke={shade(color, 0.5)} strokeWidth={4}
               strokeOpacity={0.8 * fade * (1 - age / period)} />
      <ellipse cx={at.x} cy={at.y} rx={thick * 0.6} ry={thick * 0.2} fill={shade(color, 0.6)} fillOpacity={0.7 * fade} />
      {drops}
    </g>;
  }
  return (
    <Svg>
      <path d={body} fill={color} fillOpacity={0.95 * fade} stroke={shade(color, -0.35)} strokeOpacity={0.8 * fade} strokeWidth={3}
            strokeLinejoin="round" style={{filter: `drop-shadow(0 0 8px ${shade(color, 0.2)})`}} />
      <path d={path(mid)} stroke="#ffffff" strokeOpacity={0.55 * fade} strokeWidth={Math.max(3, thick * 0.16)} fill="none"
            strokeLinecap="round" strokeDasharray="26 30" strokeDashoffset={-local * 7} />
      {drips}
      {splash}
    </Svg>
  );
};

const path = (pts: Pt[]) => pts.map((p, i) => `${i ? 'L' : 'M'}${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(' ');

const Svg: React.FC<{children: React.ReactNode}> = ({children}) => (
  <svg style={{position: 'absolute', left: 0, top: 0, overflow: 'visible', pointerEvents: 'none'}} width={1} height={1}>{children}</svg>
);

// The faint guide line from source to destination, drawing itself, with an arrowhead once it arrives. Its style
// varies by flow: dashes, dots, or a thin line with chevrons along it.
const Guide: React.FC<{c: ReturnType<typeof curve>; g: number; fade: number; color: string; seed: number}> = ({c, g, fade, color, seed}) => {
  if (g <= 0 || fade <= 0) return null;
  const pts = Array.from({length: 25}, (_, i) => c.at((i / 24) * g));
  const end = c.at(g), ang = c.dir(Math.max(0.02, g));
  const head = 14 + rnd(seed, 60) * 6, back = {x: end.x - Math.cos(ang) * head, y: end.y - Math.sin(ang) * head};
  const px = -Math.sin(ang) * head * 0.6, py = Math.cos(ang) * head * 0.6;
  const style = Math.floor(rnd(seed, 61) * 3);             // 0 dashes, 1 dots, 2 thin line + chevrons
  const line = style === 0 ? {w: 5, dash: `${8 + Math.round(rnd(seed, 62) * 8)} ${10 + Math.round(rnd(seed, 63) * 8)}`, cap: 'round' as const}
    : style === 1 ? {w: 6, dash: `0.1 ${14 + Math.round(rnd(seed, 64) * 8)}`, cap: 'round' as const}
    : {w: 2.5, dash: undefined, cap: 'round' as const};
  const chevrons = style === 2 ? [0.3, 0.55, 0.8].filter((q) => q < g).map((q, i) => {
    const p = c.at(q), a2 = c.dir(q), s = 9;
    const l = {x: p.x - Math.cos(a2) * s + -Math.sin(a2) * s, y: p.y - Math.sin(a2) * s + Math.cos(a2) * s};
    const r = {x: p.x - Math.cos(a2) * s - -Math.sin(a2) * s, y: p.y - Math.sin(a2) * s - Math.cos(a2) * s};
    return <path key={i} d={`M${l.x} ${l.y} L${p.x} ${p.y} L${r.x} ${r.y}`} stroke={color} strokeOpacity={0.5 * fade} strokeWidth={4}
                 fill="none" strokeLinecap="round" strokeLinejoin="round" />;
  }) : null;
  return (
    <Svg>
      <path d={path(pts)} stroke={color} strokeOpacity={0.32 * fade} strokeWidth={line.w} strokeDasharray={line.dash} fill="none"
            strokeLinecap={line.cap} />
      {chevrons}
      {g > 0.97 ? <polygon points={`${end.x},${end.y} ${back.x + px},${back.y + py} ${back.x - px},${back.y - py}`}
                           fill={color} fillOpacity={0.55 * fade} /> : null}
    </Svg>
  );
};

const Pulse: React.FC<{at: Pt; age: number; color: string}> = ({at, age, color}) => {
  if (age < 0 || age > 14) return null;
  const r = 14 + age * 3.2;
  return <div style={{position: 'absolute', left: at.x - r, top: at.y - r, width: 2 * r, height: 2 * r, borderRadius: '50%',
                      border: `4px solid ${color}`, opacity: 0.7 * (1 - age / 14), pointerEvents: 'none'}} />;
};

export type FlowProps = {
  a: Pt; b: Pt;                 // from, to
  stuff: string;                // what flows (motions.py STUFF, "obj:..." drawn things, or anything for `item`)
  color?: string;
  local: number; start: number; end: number;      // frames: now, and the flow's window within the sentence
  seed: number;                 // the video + the flow + its place in the video (every flow looks its own way)
  kind?: Kind;                  // forced (else from the stuff)
  guide?: boolean;              // the direction line (off for jets and intakes, where the source is obvious)
  converge?: boolean;           // items come in from a fan towards b (an intake)
  item: (k: number, size: number, age: number) => React.ReactNode;   // draws one hopping item
};

export const Flow: React.FC<FlowProps> = (props) => {
  const {a, b, stuff, local, start, end, seed} = props;
  const kind = props.kind || kindOf(stuff);
  const color = props.color || (kind === 'bolt' ? '#ffd166' : kind === 'wisp' ? '#dff4ff' : kind === 'ripple' ? '#7ff3ff' : '#ffffff');
  if (local < start || local > end + 16) return null;
  const c = kind === 'pour' ? pourCurve(a, b) : curve(a, b, seed, false);
  const span = Math.max(12, end - start);
  const fade = local > end ? 1 - (local - end) / 16 : 1;
  const g = clamp01((local - start) / (8 + rnd(seed, 9) * 6));
  const guide = props.guide !== false && kind !== 'pour' ? <Guide c={c} g={g} fade={fade} color={color} seed={seed} /> : null;

  // how many and how fast: few, one after another, each crossing in about 0.6-1.2 s, all of it varied by the seed
  const travel = Math.min(38, Math.max(18, c.dist / 22)) * (0.8 + rnd(seed, 3) * 0.4);
  const count = kind === 'hop' ? 3 + Math.floor(rnd(seed, 4) * 3) : kind === 'packet' ? 4 + Math.floor(rnd(seed, 4) * 3)
    : kind === 'wisp' ? 3 + Math.floor(rnd(seed, 4) * 3) : kind === 'ripple' ? 2 + Math.floor(rnd(seed, 4) * 3) : 0;
  const every = count > 1 ? Math.max(7, (span - travel) / (count - 1)) : span;
  const lanes = 1 + Math.floor(rnd(seed, 11) * 3);         // packets: 1-3 lanes
  const hopHeight = 8 + rnd(seed, 12) * 26, hops = 1 + Math.floor(rnd(seed, 13) * 3), tilt = 10 + rnd(seed, 14) * 40;
  const wiggle = {freq: 8 + rnd(seed, 15) * 14, amp: 4 + rnd(seed, 16) * 12, width: 3 + rnd(seed, 17) * 4, len: 0.12 + rnd(seed, 18) * 0.16};
  const arc = 0.5 + rnd(seed, 19) * 0.6;                   // ripples: how wide each arc is

  const items: React.ReactNode[] = [];
  const arrivals: number[] = [];
  for (let k = 0; k < count; k++) {
    const born = start + 4 + k * every * (0.8 + rnd(seed, 10 + k) * 0.4);
    const speed = travel * (0.8 + rnd(seed, 20 + k) * 0.4);
    const q = (local - born) / speed;
    arrivals.push(born + speed);
    if (q <= 0 || q >= 1) continue;
    let lane = (rnd(seed, 30 + k) - 0.5) * 36;
    if (kind === 'packet') lane = ((k % lanes) - (lanes - 1) / 2) * 30;
    if (props.converge) lane *= 4 * (1 - q);
    if (kind === 'hop') {
      const e = smooth(q);
      const p = c.at(e, lane);
      const hop = Math.abs(Math.sin(e * Math.PI * hops)) * hopHeight;
      const size = 36 + rnd(seed, 40 + k) * 18;
      const sink = q > 0.8 ? 1 - ((q - 0.8) / 0.2) * 0.65 : Math.min(1, 0.55 + q * 3);
      items.push(<div key={k} style={{position: 'absolute', left: p.x, top: p.y - hop, opacity: Math.min(1, q * 8, (1 - q) * 6) * fade,
                                      transform: `translate(-50%, -50%) rotate(${(rnd(seed, 50 + k) - 0.5) * tilt * Math.sin(q * Math.PI)}deg) scale(${sink})`,
                                      filter: 'drop-shadow(0 8px 10px rgba(0,0,0,0.45))', pointerEvents: 'none'}}>{props.item(k, size, q * 20)}</div>);
    } else if (kind === 'packet') {
      const p = c.at(q, lane);
      const pill = rnd(seed, 70) < 0.5, w = 30 + rnd(seed, 71) * 16;
      const tint = props.color || '#2ee6a6';
      items.push(<div key={k} style={{position: 'absolute', left: p.x, top: p.y, transform: 'translate(-50%, -50%)',
                                      opacity: Math.min(1, q * 8, (1 - q) * 8) * fade, pointerEvents: 'none',
                                      width: w, height: 24, borderRadius: pill ? 12 : 6, background: '#0f2b2a', border: `3px solid ${tint}`,
                                      boxShadow: `0 0 12px ${tint}`, display: 'flex', alignItems: 'center', justifyContent: 'center',
                                      fontFamily: 'monospace', fontWeight: 900, fontSize: 15, color: tint}}>{(seed + k) % 2 ? '1' : '0'}</div>);
    } else if (kind === 'wisp') {
      const lo = Math.max(0, q - wiggle.len), pts = Array.from({length: 9}, (_, i) => {
        const t = lo + ((q - lo) * i) / 8;
        return c.at(t, lane + Math.sin(t * wiggle.freq + k * 2 + local / 5) * wiggle.amp);
      });
      items.push(<Svg key={k}><path d={path(pts)} stroke={color} strokeWidth={wiggle.width} strokeOpacity={0.85 * Math.sin(Math.PI * q) * fade}
                                    fill="none" strokeLinecap="round" style={{filter: `drop-shadow(0 0 6px ${color})`}} /></Svg>);
    } else if (kind === 'ripple') {
      const p = c.at(q), ang = c.dir(q), r = 16 + q * 28;
      const a0 = ang - arc, a1 = ang + arc;
      items.push(<Svg key={k}><path d={`M${p.x + Math.cos(a0) * r} ${p.y + Math.sin(a0) * r} A${r} ${r} 0 0 1 ${p.x + Math.cos(a1) * r} ${p.y + Math.sin(a1) * r}`}
                                    stroke={color} strokeWidth={5 + rnd(seed, 72) * 3} strokeOpacity={Math.sin(Math.PI * q) * fade} fill="none"
                                    strokeLinecap="round" style={{filter: `drop-shadow(0 0 8px ${color})`}} /></Svg>);
    }
  }

  // continuous kinds
  let body: React.ReactNode = null;
  if (kind === 'bolt') {
    const grow = clamp01((local - start) / 8);
    const tick = Math.floor(local / (2 + Math.floor(rnd(seed, 80) * 3)));
    const jag = 28 + rnd(seed, 81) * 36;
    if (grow > 0 && tick % 5 !== 4) {                      // it flickers
      const pts = Array.from({length: 11}, (_, i) => c.at((i / 10) * grow, i === 0 || i === 10 ? 0 : (rnd(seed + tick, i) - 0.5) * jag));
      const forkAt = 3 + Math.floor(rnd(seed + tick, 20) * 5);
      const fork = rnd(seed, 82) < 0.6 && grow > 0.6
        ? [pts[forkAt], {x: pts[forkAt].x + (rnd(seed + tick, 21) - 0.5) * 70, y: pts[forkAt].y + 25 + rnd(seed + tick, 22) * 40}] : null;
      body = <Svg><path d={path(pts)} stroke={color} strokeWidth={10} strokeOpacity={0.55 * fade} fill="none" strokeLinejoin="round"
                        style={{filter: `drop-shadow(0 0 10px ${color})`}} />
        <path d={path(pts)} stroke="#ffffff" strokeWidth={3.5} strokeOpacity={fade} fill="none" strokeLinejoin="round" />
        {fork ? <path d={path(fork)} stroke="#ffffff" strokeWidth={2.5} strokeOpacity={0.8 * fade} fill="none" /> : null}</Svg>;
      if (grow >= 1 && tick % 5 === 0) arrivals.push(local);
    }
  } else if (kind === 'pour') {
    const grow = clamp01((local - start) / 10), drain = local > end - 8 ? clamp01((local - (end - 8)) / 10) : 0;
    if (grow > drain) body = <Liquid c={c} q0={drain} q1={grow} landed={grow >= 1 && drain < 1} color={props.color || '#5aa9ff'}
                                     seed={seed} local={local} fade={fade} />;
  } else if (kind === 'flame') {
    const grow = clamp01((local - start) / 8);
    const spread = 26 + rnd(seed, 91) * 18;
    const side = (s: number, width: number, reach: number) => Array.from({length: 10}, (_, i) => {
      const t = (i / 9) * grow * reach;
      return c.at(t, s * (4 + t * width) * (1 + Math.sin(local / 2 + i) * 0.18));
    });
    const outer = [...side(1, spread, 1), ...side(-1, spread, 1).reverse()];
    const core = [...side(1, spread * 0.4, 0.6), ...side(-1, spread * 0.4, 0.6).reverse()];
    body = <Svg><path d={path(outer) + 'Z'} fill={props.color || '#ff7a2b'} fillOpacity={0.8 * fade} />
      <path d={path(core) + 'Z'} fill="#ffd166" fillOpacity={0.9 * fade} /></Svg>;
  }
  const pulses = props.guide === false && kind !== 'pour' ? [] : arrivals.map((t, i) => <Pulse key={`p${i}`} at={b} age={local - t} color={color} />);
  return <>{guide}{body}{items}{pulses}</>;
};
