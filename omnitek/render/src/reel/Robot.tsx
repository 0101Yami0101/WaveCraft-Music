import React from 'react';
import {shade} from './heroes';

// Robots for AI topics (a big slow model, a small quick one...). They act:
// - poses are verbs (point, pull, write, throw, facepalm, flex...), one-shot ones timed from `act`
//   (frames since the beat started);
// - eyes and head follow `look` (where the action is, -1..1 each way);
// - a prop can sit in the front hand (red pen, coffee, trophy, magnifier...);
// - moods show on the screen-face and in little effects around them.
// The renderer mirrors the whole robot to face its target, so poses are drawn facing right.
// Drawn in a 360x560 box.

type P = [number, number];
const lerp = (a: number, b: number, t: number) => a + (b - a) * t;
const clamp01 = (v: number) => Math.max(0, Math.min(1, v));

export const arm = (s: P, hand: P, l1: number, l2: number, out: number): [P, P] => {
  let dx = hand[0] - s[0], dy = hand[1] - s[1];
  let d = Math.hypot(dx, dy);
  const max = l1 + l2 - 0.5;
  if (d > max) { dx *= max / d; dy *= max / d; d = max; }
  const a = Math.acos(Math.max(-1, Math.min(1, (l1 * l1 + d * d - l2 * l2) / (2 * l1 * Math.max(d, 1)))));
  const base = Math.atan2(dy, dx);
  const c1: P = [s[0] + l1 * Math.cos(base + a), s[1] + l1 * Math.sin(base + a)];
  const c2: P = [s[0] + l1 * Math.cos(base - a), s[1] + l1 * Math.sin(base - a)];
  return [(c1[0] - c2[0]) * out >= 0 ? c1 : c2, [s[0] + dx, s[1] + dy]];
};

type Pose = {r: P; l: P; hop?: number; tilt?: number; lean?: number; propTurn?: number};

// Hand targets per pose (r = the front arm, on the side the robot faces).
export const hands = (pose: string, f: number, act = 999): Pose => {
  const s = Math.sin, c = Math.cos;
  switch (pose) {
    case 'point': return {r: [330, 250 + s(f / 9) * 6], l: [70, 420], tilt: 4};
    case 'hold': return {r: [318, 330 + s(f / 11) * 4], l: [96, 360], tilt: 2};       // holding something out front
    case 'pour': return {r: [340, 236 + s(f / 6) * 5], l: [110, 330], tilt: 6, lean: 4};  // arm raised, tipping it
    case 'wave': return {r: [300 + s(f / 3.5) * 30, 120], l: [70, 420], tilt: -4};
    case 'think': return {r: [200, 230], l: [250, 380], tilt: -7};
    case 'celebrate': return {r: [320, 90 + s(f / 4) * 14], l: [40, 90 + Math.cos(f / 4) * 14], hop: Math.abs(s(f / 6)) * 30};
    case 'shrug': return {r: [330, 300], l: [30, 300], tilt: 5 * s(f / 25)};
    case 'walk': return {r: [230 + s(f / 6) * 36, 430], l: [130 - s(f / 6) * 36, 430], hop: Math.abs(s(f / 6)) * 8};
    // gripping a rope out to the side with both hands, leaning back and heaving
    case 'pull': return {r: [372, 318 + s(f / 3) * 6], l: [250, 330 + s(f / 3 + 1) * 6], tilt: -8, lean: -10 + s(f / 3.5) * 2.5};
    // scribbling with the front hand, head down over the work
    case 'write': return {r: [318 + s(f / 2.2) * 12, 352 + c(f / 1.8) * 7], l: [92, 410], tilt: 8, propTurn: s(f / 2.2) * 10};
    case 'facepalm': return {r: [205, 150], l: [70, 420], tilt: -12};
    case 'flex': return {r: [318, 170 + s(f / 8) * 6], l: [42, 170 + s(f / 8) * 6], hop: Math.abs(s(f / 10)) * 6};
    case 'throw': {                                  // one throw: wind up (back), fling (forward), follow through
      const k = act < 14 ? clamp01(act / 14) : 1 - clamp01((act - 14) / 6);
      return {r: [lerp(372, 250, k), lerp(300, 110, k)], l: [70, 420], tilt: lerp(6, -6, k), lean: lerp(-5, 7, k)};
    }
    default: return {r: [292 + s(f / 7) * 14, 380 + Math.cos(f / 9) * 18], l: [70, 420], tilt: s(f / 40) * 3};
  }
};

export const Face: React.FC<{mood: string; f: number; c: string; lx: number; ly: number}> = ({mood, f, c, lx, ly}) => {
  const blink = f % 110 > 104 ? 0.15 : 1;
  const ox = lx * 8, oy = ly * 6;                      // pupils follow the action
  const eye = (cx: number) => {
    const x = cx + ox, y = 122 + oy;
    switch (mood) {
      case 'happy': case 'proud':
        return <path d={`M${x - 16} ${y + 6} Q${x} ${y - 14} ${x + 16} ${y + 6}`} stroke={c} strokeWidth={8} fill="none" strokeLinecap="round" />;
      case 'tired':
        return <g><rect x={x - 16} y={y - 4} width={32} height={10} rx={5} fill={c} /><path d={`M${x - 18} ${y - 6} H${x + 18}`} stroke={c} strokeWidth={5} /></g>;
      case 'shocked':
        return <g><circle cx={cx} cy={122} r={18} fill="none" stroke={c} strokeWidth={6} /><circle cx={x} cy={y} r={6} fill={c} /></g>;
      case 'angry':
        return <g><circle cx={x} cy={y + 4} r={10} fill="#ff5470" /><path d={`M${cx - 18} ${cx < 180 ? 104 : 112} L${cx + 18} ${cx < 180 ? 112 : 104}`} stroke="#ff5470" strokeWidth={7} strokeLinecap="round" /></g>;
      case 'worried':
        return <g><ellipse cx={x} cy={y + 2} rx={11} ry={13 * blink} fill={c} /><path d={`M${cx - 16} ${cx < 180 ? 102 : 108} L${cx + 16} ${cx < 180 ? 108 : 102}`} stroke={c} strokeWidth={6} strokeLinecap="round" transform={`scale(-1 1) translate(${-2 * cx} 0)`} /></g>;
      case 'smug':                                     // half-lidded, one brow up
        return <g><path d={`M${x - 15} ${y} H${x + 15}`} stroke={c} strokeWidth={7} strokeLinecap="round" />
          <ellipse cx={x} cy={y + 5} rx={10} ry={6} fill={c} />
          {cx > 180 ? <path d={`M${cx - 16} 98 Q${cx} 88 ${cx + 16} 96`} stroke={c} strokeWidth={5} fill="none" strokeLinecap="round" /> : null}</g>;
      case 'strained':                                 // squeezed shut: > <
        return <path d={cx < 180 ? `M${cx - 14} 112 L${cx + 12} 122 L${cx - 14} 132` : `M${cx + 14} 112 L${cx - 12} 122 L${cx + 14} 132`}
                     stroke={c} strokeWidth={7} fill="none" strokeLinecap="round" strokeLinejoin="round" />;
      case 'confused':                                 // one big eye, one small
        return cx < 180 ? <circle cx={x} cy={y} r={15} fill="none" stroke={c} strokeWidth={6} /> : <circle cx={x} cy={y + 2} r={7} fill={c} />;
      case 'excited':                                  // big shiny eyes
        return <g><circle cx={x} cy={y} r={17} fill={c} /><circle cx={x - 6} cy={y - 6} r={6} fill="#ffffff" /></g>;
      default:
        return <ellipse cx={x} cy={y} rx={12} ry={14 * blink} fill={c} />;
    }
  };
  const mouth = mood === 'happy' || mood === 'proud' ? 'M154 152 Q180 172 206 152'
    : mood === 'worried' || mood === 'tired' ? 'M158 160 Q170 152 180 160 Q190 168 202 160'
    : mood === 'angry' ? 'M156 164 Q180 148 204 164'
    : mood === 'smug' ? 'M160 160 Q184 166 206 148'
    : mood === 'confused' ? 'M158 160 Q166 153 174 160 Q182 167 190 160 Q198 153 204 160'
    : mood === 'shocked' || mood === 'strained' || mood === 'excited' ? '' : 'M162 158 H198';
  return (
    <g>
      {eye(150)}{eye(210)}
      {mood === 'shocked' ? <ellipse cx={180} cy={162} rx={12} ry={14} fill={c} /> : null}
      {mood === 'excited' ? <path d="M156 150 Q180 182 204 150 Z" fill={c} /> : null}
      {mood === 'strained' ? <g><rect x={154} y={148} width={52} height={22} rx={6} fill={c} />
        {[0, 1, 2].map((i) => <line key={i} x1={167 + i * 13} y1={148} x2={167 + i * 13} y2={170} stroke="#0c1424" strokeWidth={3} />)}
        <line x1={154} y1={159} x2={206} y2={159} stroke="#0c1424" strokeWidth={3} /></g> : null}
      {mouth ? <path d={mouth} stroke={mood === 'angry' ? '#ff5470' : c} strokeWidth={6} fill="none" strokeLinecap="round" /> : null}
    </g>
  );
};

// Props held in the front hand (drawn at the hand, in robot units).
export const Prop: React.FC<{kind: string; at: P; f: number; turn?: number}> = ({kind, at, f, turn = 0}) => {
  const g = (children: React.ReactNode, rot = 0) => <g transform={`translate(${at[0]} ${at[1]}) rotate(${rot + turn})`}>{children}</g>;
  switch (kind) {
    case 'pen': return g(<g>
      <rect x={-11} y={-92} width={22} height={88} rx={8} fill="#e8283c" stroke="#7a0f1a" strokeWidth={3} />
      <rect x={-11} y={-92} width={22} height={24} rx={8} fill="#2a2f3e" />
      <path d="M-9 -4 L0 22 L9 -4 Z" fill="#f3e3c3" /><path d="M-3 12 L0 22 L3 12 Z" fill="#e8283c" /></g>, 28);
    case 'magnifier': return g(<g>
      <rect x={-8} y={-10} width={16} height={56} rx={6} fill="#4a3a2a" transform="rotate(-35)" />
      <circle cx={34} cy={-46} r={34} fill="rgba(190,235,255,0.25)" stroke="#d9e2ee" strokeWidth={9} />
      <path d="M18 -62 Q26 -70 38 -70" stroke="#ffffff" strokeWidth={5} fill="none" opacity={0.8} /></g>);
    case 'coffee': return g(<g>
      <rect x={-24} y={-54} width={48} height={56} rx={8} fill="#f2f4f8" stroke="#9aa6c7" strokeWidth={3} />
      <path d="M24 -44 q20 0 20 16 q0 16 -20 16" stroke="#f2f4f8" strokeWidth={8} fill="none" />
      <rect x={-24} y={-34} width={48} height={12} fill="#e8283c" />
      {[0, 1].map((i) => <path key={i} d={`M${-8 + i * 16} -62 q-8 -12 0 -24 q8 -12 0 -24`} stroke="#e8ecf5" strokeWidth={5} fill="none"
                                opacity={0.3 + 0.4 * ((Math.sin(f / 6 + i * 2) + 1) / 2)} strokeLinecap="round"
                                transform={`translate(0 ${-((f / 2 + i * 10) % 12)})`} />)}</g>);
    case 'megaphone': return g(<g>
      <path d="M-10 -14 L60 -46 L60 22 L-10 0 Z" fill="#ffbe3d" stroke="#8a5a00" strokeWidth={3} />
      <rect x={-22} y={-16} width={16} height={22} rx={4} fill="#2a2f3e" />
      {[0, 1, 2].map((i) => <path key={i} d={`M${72 + i * 14} -40 q10 28 0 56`} stroke="#ffffff" strokeWidth={4} fill="none"
                                  opacity={(Math.sin(f / 3 - i) + 1) / 2} />)}</g>);
    case 'clipboard': return g(<g>
      <rect x={-34} y={-96} width={68} height={92} rx={8} fill="#a0703c" />
      <rect x={-26} y={-84} width={52} height={74} rx={4} fill="#f5f7fb" />
      <rect x={-14} y={-102} width={28} height={14} rx={5} fill="#5b6478" />
      {[0, 1, 2, 3].map((i) => <rect key={i} x={-18} y={-72 + i * 15} width={i === 3 ? 22 : 36} height={5} rx={2} fill="#9aa6c7" />)}</g>, -8);
    case 'trophy': return g(<g>
      <path d="M-30 -96 H30 Q30 -46 0 -40 Q-30 -46 -30 -96 Z" fill="#ffd166" stroke="#a37a12" strokeWidth={3} />
      <path d="M-30 -86 q-22 0 -18 18 q4 14 20 14 M30 -86 q22 0 18 18 q-4 14 -20 14" stroke="#ffd166" strokeWidth={7} fill="none" />
      <rect x={-6} y={-42} width={12} height={24} fill="#ffd166" /><rect x={-22} y={-20} width={44} height={14} rx={4} fill="#a37a12" />
      <path d="M-14 -84 L-8 -60" stroke="#ffffff" strokeWidth={5} opacity={0.6} strokeLinecap="round" /></g>);
    case 'wrench': return g(<g>
      <rect x={-8} y={-86} width={16} height={86} rx={6} fill="#b9c2d3" />
      <path d="M-24 -96 a24 24 0 1 0 48 0 l-12 0 l0 14 l-24 0 l0 -14 Z" fill="#b9c2d3" /></g>, 20);
    case 'stopwatch': return g(<g>
      <circle cx={0} cy={-44} r={36} fill="#f5f7fb" stroke="#5b6478" strokeWidth={6} />
      <rect x={-7} y={-92} width={14} height={14} rx={3} fill="#5b6478" />
      <line x1={0} y1={-44} x2={Math.sin(f / 4) * 26} y2={-44 - Math.cos(f / 4) * 26} stroke="#e8283c" strokeWidth={5} strokeLinecap="round" /></g>);
    default: return null;
  }
};

export const MoodFx: React.FC<{mood: string; f: number; x: number; y: number; scale?: number}> = ({mood, f, x, y, scale = 1}) => {
  const st: React.CSSProperties = {position: 'absolute', left: x, top: y, transform: `scale(${scale})`, transformOrigin: '0 0', pointerEvents: 'none'};
  if (mood === 'worried' || mood === 'strained') {
    const drops = mood === 'strained' ? [0, 1] : [0];
    return <div style={st}>{drops.map((i) => {
      const drip = ((f / (mood === 'strained' ? 24 : 40)) + i / 2) % 1;
      return <svg key={i} width={60} height={90} style={{position: 'absolute', left: i * -230}}>
        <path d={`M30 ${10 + drip * 40} q-14 22 0 30 q14 -8 0 -30z`} fill="#7cc8ff" opacity={1 - drip * 0.6} /></svg>;
    })}{mood === 'strained' ? [0, 1, 2].map((i) => (
      <div key={`l${i}`} style={{position: 'absolute', left: -280 - i * 6, top: 150 + i * 40, width: 40, height: 6, borderRadius: 3,
                                 background: '#ffffff', opacity: 0.35 + 0.35 * Math.abs(Math.sin(f / 2 + i))}} />)) : null}</div>;
  }
  if (mood === 'tired') {
    return <div style={st}>{[0, 1, 2].map((i) => {
      const p = ((f / 50) + i / 3) % 1;
      return <div key={i} style={{position: 'absolute', left: p * 70, top: -p * 90, fontSize: 30 + p * 26, fontWeight: 900, color: '#cfd8ff', opacity: Math.sin(Math.PI * p)}}>z</div>;
    })}</div>;
  }
  if (mood === 'shocked' || mood === 'excited') {
    return <div style={{...st, fontSize: 96, fontWeight: 900, color: '#ffd166', transform: `scale(${scale * (1 + Math.abs(Math.sin(f / 4)) * 0.15)}) rotate(10deg)`,
                        textShadow: '0 6px 20px rgba(0,0,0,0.5)'}}>!</div>;
  }
  if (mood === 'confused') {
    return <div style={{...st, fontSize: 100, fontWeight: 900, color: '#cfd8ff',
                        transform: `scale(${scale}) translateY(${Math.sin(f / 10) * 8}px) rotate(${Math.sin(f / 14) * 12}deg)`,
                        textShadow: '0 6px 20px rgba(0,0,0,0.5)'}}>?</div>;
  }
  if (mood === 'proud' || mood === 'happy') {
    return <div style={st}>{[0, 1, 2, 3].map((i) => {
      const a = f / 20 + i * 1.6;
      const s = (Math.sin(f / 6 + i * 2) + 1) / 2;
      return <svg key={i} width={40} height={40} style={{position: 'absolute', left: Math.cos(a) * 70, top: Math.sin(a) * 40, transform: `scale(${0.4 + s * 0.8})`}}>
        <path d="M20 0 L24 16 L40 20 L24 24 L20 40 L16 24 L0 20 L16 16 Z" fill="#ffd166" /></svg>;
    })}</div>;
  }
  if (mood === 'angry') {
    return <div style={st}>{[0, 1].map((i) => {
      const p = ((f / 30) + i / 2) % 1;
      return <div key={i} style={{position: 'absolute', left: (i ? 50 : -50) + (i ? 1 : -1) * p * 30, top: -p * 60, width: 30 + p * 30, height: 30 + p * 30,
                                  borderRadius: '50%', background: '#e8ecf5', opacity: 0.8 * (1 - p)}} />;
    })}</div>;
  }
  return null;
};

export type RobotLook = {head?: string; body?: string; legs?: string; antenna?: string};

// Screen rectangles per head (the mood face is drawn into them) and where each head's top is (antennas sit there).
const HEADS: Record<string, {screen: [number, number, number, number]; top: number}> = {
  box: {screen: [104, 64, 152, 124], top: 40}, round: {screen: [110, 74, 140, 110], top: 32},
  dome: {screen: [104, 96, 152, 104], top: 30}, tv: {screen: [80, 80, 168, 118], top: 60}, tall: {screen: [126, 60, 108, 126], top: 10},
};

export const Robot: React.FC<{mood?: string; pose?: string; color: string; height: number; f: number; hop?: number;
                              look?: [number, number]; prop?: string | null; act?: number; build?: RobotLook}> =
  ({mood = 'calm', pose = 'talk', color, height, f, hop = 0, look = [0, 0], prop = null, act = 999, build = {}}) => {
  const head = HEADS[build.head || 'box'] ? build.head || 'box' : 'box';
  const bodyKind = build.body || 'box';
  const legs = build.legs || 'legs';
  const antenna = build.antenna || 'single';
  const h = hands(pose, f, act);
  const hover = legs === 'hover' ? Math.sin(f / 10) * 8 + 14 : 0;
  const bounce = (h.hop || 0) + hop + hover + (mood === 'tired' ? 0 : Math.abs(Math.sin(f / 18)) * 4);
  const sag = mood === 'tired' ? 14 : 0;
  const jitter = mood === 'strained' ? Math.sin(f * 2.7) * 3 : 0;
  const inset = bodyKind === 'slim' ? 26 : bodyKind === 'barrel' ? -10 : 0;
  const sR: P = [262 - inset, 262 + sag], sL: P = [98 + inset, 262 + sag];
  const [eR, hR] = arm(sR, h.r, 90, 86, 1);
  const [eL, hL] = arm(sL, h.l, 90, 86, -1);
  const body = shade(color, 0.95), dark = shade(color, 0.6), light = shade(color, 1.2);
  const screen = mood === 'angry' ? '#2a0b12' : '#0c1424';
  const faceC = mood === 'angry' ? '#ff5470' : '#7ff3ff';
  const lx = Math.max(-1, Math.min(1, look[0])), ly = Math.max(-1, Math.min(1, look[1]));
  // The back arm is drawn behind the torso, so a hand that ends up over the torso (crossed arms,
  // "think", "pull") would vanish: such an arm is drawn in front instead. Decided once per pose
  // (from its resting frame, after the arm's reach), so a swinging arm never flips layers.
  const rest = arm(sL, hands(pose, 0, 999).l, 90, 86, -1)[1];
  const backInFront = rest[0] > 96 && rest[0] < 264 && rest[1] > 246 && rest[1] < 440;
  const limb = (a: P, b: P, c: P) => (
    <g>
      <path d={`M${a[0]} ${a[1]} L${b[0]} ${b[1]} L${c[0]} ${c[1]}`} stroke={dark} strokeWidth={30} strokeLinecap="round" strokeLinejoin="round" fill="none" />
      <circle cx={b[0]} cy={b[1]} r={14} fill={body} />
      <circle cx={c[0]} cy={c[1]} r={20} fill={light} stroke={dark} strokeWidth={4} />
    </g>
  );
  const [sx, sy, sw, sh] = HEADS[head].screen;
  const k = Math.min(sw / 152, sh / 124);
  const faceAt = `translate(${sx + sw / 2 - 180 * k} ${sy + sh / 2 - 126 * k + sag}) scale(${k})`;
  const top = HEADS[head].top + sag;
  const lowerLegs = (() => {
    switch (legs) {
      case 'treads': return (<g><rect x={74} y={452} width={212} height={84} rx={40} fill="#1b2130" />
        {[118, 180, 242].map((x) => <g key={x} transform={`rotate(${f * 6} ${x} 494)`}><circle cx={x} cy={494} r={28} fill="#3a4258" />
          <path d={`M${x - 20} 494 H${x + 20} M${x} 474 V514`} stroke="#1b2130" strokeWidth={6} /></g>)}
        <rect x={138} y={430} width={84} height={30} rx={10} fill={dark} /></g>);
      case 'wheel': return (<g><rect x={164} y={430} width={32} height={50} rx={10} fill={dark} />
        <g transform={`rotate(${f * 8} 180 496)`}><circle cx={180} cy={496} r={46} fill="#1b2130" /><circle cx={180} cy={496} r={30} fill="#3a4258" />
          {[0, 60, 120].map((a) => <line key={a} x1={180} y1={466} x2={180} y2={526} stroke="#1b2130" strokeWidth={6} transform={`rotate(${a} 180 496)`} />)}</g></g>);
      case 'hover': return (<g><path d="M120 440 Q180 474 240 440" stroke={dark} strokeWidth={14} fill="none" strokeLinecap="round" />
        <ellipse cx={180} cy={480} rx={70} ry={16} fill="#7ff3ff" opacity={0.35 + 0.2 * Math.sin(f / 5)} />
        <ellipse cx={180} cy={480} rx={38} ry={8} fill="#ffffff" opacity={0.6} /></g>);
      default: return (<g><rect x={118} y={430} width={40} height={90} rx={14} fill={dark} /><rect x={202} y={430} width={40} height={90} rx={14} fill={dark} />
        <rect x={98} y={506} width={76} height={30} rx={15} fill="#1b2130" /><rect x={186} y={506} width={76} height={30} rx={15} fill="#1b2130" /></g>);
    }
  })();
  const torso = (() => {
    switch (bodyKind) {
      case 'round': return <g><ellipse cx={180} cy={344 + sag / 2} rx={104} ry={108 - sag / 2} fill={body} /><ellipse cx={180} cy={300 + sag} rx={80} ry={40} fill="#fff" opacity={0.1} /></g>;
      case 'barrel': return (<g><rect x={74} y={236 + sag} width={212} height={210 - sag} rx={30} fill={body} />
        {[290, 390].map((y) => <rect key={y} x={74} y={y + sag / 2} width={212} height={14} fill={dark} />)}</g>);
      case 'slim': return <g><rect x={114} y={236 + sag} width={132} height={200 - sag} rx={40} fill={body} /><rect x={114} y={236 + sag} width={132} height={50} rx={25} fill="#fff" opacity={0.12} /></g>;
      default: return <g><rect x={86} y={236 + sag} width={188} height={210 - sag} rx={42} fill={body} /><rect x={86} y={236 + sag} width={188} height={60} rx={30} fill="#fff" opacity={0.12} /></g>;
    }
  })();
  const headShape = (() => {
    switch (head) {
      case 'round': return <circle cx={180} cy={128 + sag} r={98} fill={body} />;
      case 'dome': return <path d={`M86 ${216 + sag} V${120 + sag} Q86 ${30 + sag} 180 ${30 + sag} Q274 ${30 + sag} 274 ${120 + sag} V${216 + sag} Z`} fill={body} />;
      case 'tv': return (<g><rect x={60} y={60 + sag} width={240} height={156} rx={24} fill={body} />
        <circle cx={278} cy={108 + sag} r={8} fill={dark} /><circle cx={278} cy={140 + sag} r={8} fill={dark} /></g>);
      case 'tall': return <rect x={112} y={10 + sag} width={136} height={206} rx={40} fill={body} />;
      default: return <rect x={86} y={40 + sag} width={188} height={176} rx={46} fill={body} />;
    }
  })();
  const aerial = (() => {
    const glow = 0.55 + 0.45 * ((Math.sin(f / 14) + 1) / 2);
    switch (antenna) {
      case 'none': return null;
      case 'double': return (<g><path d={`M150 ${top + 4} L126 ${top - 40} M210 ${top + 4} L234 ${top - 40}`} stroke={dark} strokeWidth={7} />
        <circle cx={126} cy={top - 44} r={11} fill="#ff7a8a" opacity={glow} /><circle cx={234} cy={top - 44} r={11} fill="#5aa9ff" opacity={glow} /></g>);
      case 'dish': return (<g><line x1={180} y1={top + 4} x2={180} y2={top - 20} stroke={dark} strokeWidth={8} />
        <path d={`M146 ${top - 40} Q180 ${top - 4} 214 ${top - 40} Z`} fill={light} stroke={dark} strokeWidth={4} transform={`rotate(${Math.sin(f / 20) * 15} 180 ${top - 24})`} /></g>);
      case 'propeller': return (<g><line x1={180} y1={top + 4} x2={180} y2={top - 22} stroke={dark} strokeWidth={8} />
        <ellipse cx={180} cy={top - 26} rx={Math.abs(Math.cos(f / 2)) * 60 + 6} ry={7} fill="#ffd166" /><circle cx={180} cy={top - 26} r={7} fill={dark} /></g>);
      default: return (<g><line x1={180} y1={top + 4} x2={180} y2={top - 30} stroke={dark} strokeWidth={8} />
        <circle cx={180} cy={top - 32} r={13} fill="#ffd166" opacity={glow} /></g>);
    }
  })();
  return (
    <svg viewBox="-40 -40 440 620" height={height} style={{overflow: 'visible'}}>
      <ellipse cx={180} cy={548} rx={120 - bounce} ry={14} fill="rgba(0,0,0,0.3)" />
      <g transform={`translate(${jitter} ${-bounce}) rotate(${h.lean || 0} 180 540)`}>
        {lowerLegs}
        {!backInFront ? limb(sL, eL, hL) : null}
        {torso}
        <rect x={130} y={300 + sag} width={100} height={70} rx={16} fill="#121826" />
        {[0, 1, 2].map((i) => <rect key={i} x={142 + i * 28} y={318 + sag} width={20} height={34}
                                     rx={6} fill={(Math.floor(f / 6) + i) % 3 === 0 ? faceC : '#2c3650'} />)}
        {backInFront ? limb(sL, eL, hL) : null}
        {limb(sR, eR, hR)}
        {prop ? <Prop kind={prop} at={hR} f={f} turn={h.propTurn} /> : null}
        {/* head, turned a little towards what it's looking at */}
        <g transform={`rotate(${(h.tilt || 0) + (mood === 'tired' ? 8 : 0) + lx * 5} 180 230)`}>
          <rect x={168} y={206 + sag} width={24} height={34} rx={8} fill={dark} />
          {aerial}
          {headShape}
          <rect x={sx} y={sy + sag} width={sw} height={sh} rx={Math.min(sw, sh) * 0.24} fill={screen} />
          <rect x={sx} y={sy + sag} width={sw} height={sh * 0.3} rx={Math.min(sw, sh) * 0.15} fill="#fff" opacity={0.06} />
          <g transform={faceAt}><Face mood={mood} f={f} c={faceC} lx={lx} ly={ly} /></g>
          {head !== 'tv' ? <><rect x={head === 'tall' ? 96 : 70} y={100 + sag} width={18} height={50} rx={9} fill={dark} />
            <rect x={head === 'tall' ? 246 : 272} y={100 + sag} width={18} height={50} rx={9} fill={dark} /></> : null}
        </g>
      </g>
    </svg>
  );
};

// Where the front hand is, in robot units relative to the box (x from the centre line, y from the top),
// divided by the box height (620): things that attach to the hand (a hauled object's rope) use it.
export const gripPoint = (pose: string, f: number) => {
  const h = hands(pose, f);
  const [, hR] = arm([262, 262], h.r, 90, 86, 1);
  return {x: (hR[0] - 180) / 620, y: (hR[1] + 40) / 620};
};

export const blendNum = lerp;
