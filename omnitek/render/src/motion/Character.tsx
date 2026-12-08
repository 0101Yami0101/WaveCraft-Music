import React from 'react';
import {useCurrentFrame} from 'remotion';

// OmniteK's own flat characters, drawn in code (no image files, nothing
// downloaded). A pose sets where the hands go each frame; a two-bone solver
// places the elbows, so new poses are just new hand paths. The look (skin,
// hair, shirt) comes from a seed, so one episode keeps one host.

type P = [number, number];
const SKIN = ['#f6d3b3', '#e8b48f', '#c98d63', '#9c6644', '#6f4630'];
const HAIR = ['#2b1d14', '#4a3121', '#161616', '#a55728', '#d6b46a', '#6b6f80'];
const PANTS = ['#2a2f45', '#33304a', '#1f3340', '#3b2f2f'];

const hash = (s: string) => [...String(s || 'omnitek')].reduce((a, c) => (a * 31 + c.charCodeAt(0)) >>> 0, 7);

export const lookFor = (seed: string, shirt: string) => {
  const h = hash(seed);
  return {skin: SKIN[h % SKIN.length], hair: HAIR[(h >> 3) % HAIR.length], hairStyle: (h >> 6) % 4,
          pants: PANTS[(h >> 9) % PANTS.length], shirt};
};

// Elbow position for a shoulder→hand reach; `out` picks the side the elbow bends to.
export const elbow = (s: P, hand: P, l1: number, l2: number, out: number): [P, P] => {
  let dx = hand[0] - s[0], dy = hand[1] - s[1];
  let d = Math.hypot(dx, dy);
  const max = l1 + l2 - 0.5;
  if (d > max) { dx *= max / d; dy *= max / d; d = max; }
  const h: P = [s[0] + dx, s[1] + dy];
  const a = Math.acos(Math.max(-1, Math.min(1, (l1 * l1 + d * d - l2 * l2) / (2 * l1 * Math.max(d, 1)))));
  const base = Math.atan2(dy, dx);
  const c1: P = [s[0] + l1 * Math.cos(base + a), s[1] + l1 * Math.sin(base + a)];
  const c2: P = [s[0] + l1 * Math.cos(base - a), s[1] + l1 * Math.sin(base - a)];
  return [(c1[0] - c2[0]) * out >= 0 ? c1 : c2, h];
};

type Pose = {r: P; l: P; bounce?: number; tilt?: number; shrug?: number; look?: number; walk?: number; brows?: number};

export const pose = (name: string, f: number): Pose => {
  const s = Math.sin, c = Math.cos;
  switch (name) {
    case 'point':
      return {r: [372 + s(f / 9) * 6, 236 + c(f / 11) * 6], l: [118, 440], look: 1, tilt: 3};
    case 'hold':          // holding something out front
      return {r: [352, 340 + s(f / 11) * 4], l: [170, 380], look: 0.6, tilt: 2};
    case 'pour':          // arm raised, tipping what it holds
      return {r: [376, 246 + s(f / 6) * 5], l: [180, 360], look: 1, tilt: 6};
    case 'wave':
      return {r: [318 + s(f / 3.5) * 34, 112], l: [116, 440], tilt: -3};
    case 'think':
      return {r: [214, 222], l: [252, 378], tilt: -8 + s(f / 30) * 2, look: -0.6, brows: 1};
    case 'celebrate': {
      const b = Math.abs(s(f / 6));
      return {r: [334, 52 + c(f / 4) * 14], l: [66, 52 + s(f / 4) * 14], bounce: b * 34};
    }
    case 'shrug':
      return {r: [348, 292], l: [52, 292], shrug: 16, tilt: 6 * s(f / 25)};
    case 'walk':
      return {r: [250 + s(f / 6) * 42, 452], l: [150 - s(f / 6) * 42, 452], walk: s(f / 6), bounce: Math.abs(s(f / 6)) * 8};
    case 'pull':          // both hands out to the side on a rope, heaving
      return {r: [372, 330 + s(f / 3) * 6], l: [300, 342 + s(f / 3 + 1) * 6], tilt: -8, look: 1, brows: 1};
    case 'write':         // scribbling, head down
      return {r: [320 + s(f / 2.2) * 12, 380 + c(f / 1.8) * 8], l: [110, 440], tilt: 8, look: 0.6};
    case 'facepalm':
      return {r: [214, 160], l: [110, 440], tilt: -10, brows: 1};
    case 'flex':
      return {r: [330, 160 + s(f / 8) * 6], l: [70, 160 + s(f / 8) * 6], bounce: Math.abs(s(f / 10)) * 6};
    case 'throw':
      return {r: [360 - Math.max(0, s(f / 5)) * 90, 200 + c(f / 5) * 60], l: [110, 440], tilt: s(f / 5) * 5, look: 1};
    default: // talk: one hand gestures with the speech
      return {r: [306 + s(f / 7) * 18, 372 + c(f / 9) * 26], l: [110, 440], tilt: s(f / 40) * 3};
  }
};

const lerp = (a: number, b: number, t: number) => a + (b - a) * t;
const blend = (a: Pose, b: Pose, t: number): Pose => ({
  r: [lerp(a.r[0], b.r[0], t), lerp(a.r[1], b.r[1], t)], l: [lerp(a.l[0], b.l[0], t), lerp(a.l[1], b.l[1], t)],
  bounce: lerp(a.bounce || 0, b.bounce || 0, t), tilt: lerp(a.tilt || 0, b.tilt || 0, t),
  shrug: lerp(a.shrug || 0, b.shrug || 0, t), look: lerp(a.look || 0, b.look || 0, t),
  walk: lerp(a.walk || 0, b.walk || 0, t), brows: t > 0.5 ? b.brows : a.brows,
});

const Hair: React.FC<{style: number; color: string}> = ({style, color}) => {
  if (style === 0) return <path d="M122 150 Q118 62 200 60 Q282 62 278 150 Q262 104 200 100 Q140 104 122 150Z" fill={color} />;
  if (style === 1) return (<g fill={color}><path d="M124 140 Q130 64 200 62 Q270 64 276 140 Q240 96 200 112 Q160 96 124 140Z" />
    <circle cx={200} cy={52} r={30} /></g>);
  if (style === 2) return <path d="M120 156 L132 92 L156 112 L170 70 L194 102 L212 64 L230 102 L252 74 L262 112 L282 96 L280 156 Q250 108 200 106 Q150 108 120 156Z" fill={color} />;
  return <path d="M118 210 Q104 70 200 62 Q296 70 282 210 Q276 120 200 104 Q124 120 118 210Z" fill={color} />;
};

export const Character: React.FC<{
  pose?: string; seed?: string; shirt?: string; height?: number; talking?: boolean; flip?: boolean;
  style?: React.CSSProperties; from?: string; mix?: number;
}> = ({pose: name = 'talk', seed = 'host', shirt = '#4cc9f0', height = 640, talking = true, flip = false, style, from, mix = 1}) => {
  const f = useCurrentFrame();
  const look = lookFor(seed, shirt);
  const p = from && from !== name && mix < 1 ? blend(pose(from, f), pose(name, f), Math.max(0, mix)) : pose(name, f);
  const shrug = p.shrug || 0;
  const sR: P = [250, 268 - shrug], sL: P = [150, 268 - shrug];
  const [eR, hR] = elbow(sR, p.r, 98, 92, 1);
  const [eL, hL] = elbow(sL, p.l, 98, 92, -1);
  const walk = p.walk || 0;
  const rest = pose(name, 0).l;       // decided once per pose, so a swinging arm never flips layers
  const backInFront = rest[0] > 140 && rest[0] < 262 && rest[1] > 246 && rest[1] < 478;   // the torso box (+ a hand radius)
  const footR: P = [225 + walk * 46, 668], footL: P = [175 - walk * 46, 668];
  const blink = f % 96 > 90 ? 0.12 : 1;
  const mouthOpen = talking ? 3 + Math.abs(Math.sin(f / 2.6)) * 11 * (0.5 + 0.5 * Math.abs(Math.sin(f / 11))) : 0;
  const gaze = (p.look || 0) * 5;
  const limb = (a: P, b: P, cc: P, color: string, w: number) => (
    <path d={`M${a[0]} ${a[1]} L${b[0]} ${b[1]} L${cc[0]} ${cc[1]}`} stroke={color} strokeWidth={w}
          strokeLinecap="round" strokeLinejoin="round" fill="none" />
  );
  return (
    <svg viewBox="-40 -20 480 720" height={height} style={{overflow: 'visible', transform: flip ? 'scaleX(-1)' : undefined, ...style}}>
      <ellipse cx={200} cy={690} rx={120 - (p.bounce || 0)} ry={14} fill="rgba(0,0,0,0.28)" />
      <g transform={`translate(0 ${-(p.bounce || 0)})`}>
        {/* legs */}
        {limb([180, 462], [178 - walk * 20, 566], footL, look.pants, 40)}
        {limb([220, 462], [222 + walk * 20, 566], footR, look.pants, 40)}
        <ellipse cx={footL[0] - 8} cy={footL[1] + 8} rx={34} ry={15} fill="#1a1a22" />
        <ellipse cx={footR[0] + 8} cy={footR[1] + 8} rx={34} ry={15} fill="#1a1a22" />
        {/* back arm, body, front arm (a back hand that would land on the body, e.g. "think",
            is drawn in front instead, so no pose ever loses a hand) */}
        {!backInFront ? <>{limb(sL, eL, hL, look.shirt, 36)}<circle cx={hL[0]} cy={hL[1]} r={19} fill={look.skin} /></> : null}
        <rect x={140} y={246 - shrug} width={120} height={232 + shrug} rx={56} fill={look.shirt} />
        <rect x={140} y={246 - shrug} width={120} height={232 + shrug} rx={56} fill="url(#shade)" />
        <path d={`M178 ${252 - shrug} L200 ${290 - shrug} L222 ${252 - shrug}`} fill="none" stroke="rgba(255,255,255,0.55)" strokeWidth={6} strokeLinecap="round" />
        {backInFront ? <>{limb(sL, eL, hL, look.shirt, 36)}<circle cx={hL[0]} cy={hL[1]} r={19} fill={look.skin} /></> : null}
        {limb(sR, eR, hR, look.shirt, 36)}
        <circle cx={hR[0]} cy={hR[1]} r={19} fill={look.skin} />
        {/* head */}
        <g transform={`rotate(${p.tilt || 0} 200 236)`}>
          <rect x={186} y={214 - shrug} width={28} height={36} rx={10} fill={look.skin} />
          <circle cx={200} cy={150} r={82} fill={look.skin} />
          <Hair style={look.hairStyle} color={look.hair} />
          <circle cx={156} cy={178} r={12} fill="#ff7b7b" opacity={0.28} />
          <circle cx={244} cy={178} r={12} fill="#ff7b7b" opacity={0.28} />
          <g transform={`translate(0 ${150 * (1 - blink)}) scale(1 ${blink})`}>
            <ellipse cx={170} cy={150} rx={14} ry={16} fill="#fff" />
            <ellipse cx={230} cy={150} rx={14} ry={16} fill="#fff" />
            <circle cx={172 + gaze} cy={152} r={8} fill="#1d1d28" />
            <circle cx={232 + gaze} cy={152} r={8} fill="#1d1d28" />
          </g>
          <path d={p.brows ? 'M154 122 Q170 112 184 122 M216 118 Q232 110 246 120' : 'M156 124 Q170 118 184 124 M216 124 Q230 118 244 124'}
                stroke={look.hair} strokeWidth={6} strokeLinecap="round" fill="none" />
          {mouthOpen > 0
            ? <ellipse cx={200} cy={192} rx={16} ry={mouthOpen} fill="#5a2230" />
            : <path d="M180 188 Q200 204 220 188" stroke="#5a2230" strokeWidth={6} strokeLinecap="round" fill="none" />}
        </g>
      </g>
      <defs>
        <linearGradient id="shade" x1="0" x2="1">
          <stop offset="0" stopColor="#fff" stopOpacity={0.12} />
          <stop offset="1" stopColor="#000" stopOpacity={0.18} />
        </linearGradient>
      </defs>
    </svg>
  );
};

// "..." bubbles over a thinking character.
export const ThoughtDots: React.FC<{color: string}> = ({color}) => {
  const f = useCurrentFrame();
  return (
    <div style={{display: 'flex', gap: 14}}>
      {[0, 1, 2].map((i) => (
        <span key={i} style={{width: 22 + i * 8, height: 22 + i * 8, borderRadius: '50%', background: color,
                              opacity: 0.35 + 0.65 * Math.max(0, Math.sin(f / 6 - i))}} />
      ))}
    </div>
  );
};
