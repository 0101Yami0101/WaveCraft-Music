import React from 'react';
import {elbow, pose as personPose} from '../motion/Character';
import {Prop} from './Robot';
import {shade} from './heroes';

// People for the stage, dressed for their part (owner, 2026-12-05: characters chosen from the story, as varied as
// possible, never the same few every time). The look comes from video/stage.py (random_look, or what the script
// asked for): outfit, hat, face accessory, hair, build, skin and hair colour. Everything is drawn here in code, so
// a person still acts: poses (motion/Character.tsx), moods on the face, a prop in the hand, eyes on the action.
// Drawn facing right in a 400x700 box (viewBox -40 -20 480 720); the stage mirrors it to face the other way.

type P = [number, number];
export type PersonLook = {
  outfit?: string; hat?: string; face?: string; hair?: string; build?: string; skin?: number; hair_color?: number;
  pants?: number; dark?: number;
};

export const SKIN = ['#f9dcc4', '#f1c49e', '#d9a066', '#b97a4b', '#8d5634', '#5e3a24'];
export const HAIR = ['#2b1d14', '#4a3121', '#141414', '#a55728', '#e0bf6b', '#8a8fa0', '#c2412d', '#e8e4dc'];
const PANTS = ['#2a2f45', '#33304a', '#1f3340', '#3b2f2f', '#46505f', '#2d4a3e'];
const DARK = ['#1d2540', '#2a2a30', '#3a2a22', '#20303a'];         // suits, uniforms, hats
const WIDTH: Record<string, number> = {slim: 104, average: 124, broad: 156, round: 170};

const Hair: React.FC<{style: string; color: string; back?: boolean}> = ({style, color, back}) => {
  // `back`: the parts that hang behind the head (long hair, ponytail), drawn before the head
  if (back) {
    if (style === 'long') return <path d="M116 150 Q104 250 132 300 L268 300 Q296 250 284 150 Z" fill={color} />;
    if (style === 'ponytail') return <path d="M120 120 Q70 170 96 270 Q110 230 132 190 Z" fill={color} />;
    return null;
  }
  switch (style) {
    case 'bald': return <path d="M150 84 Q170 76 186 80" stroke="#ffffff" strokeOpacity={0.35} strokeWidth={8} fill="none" strokeLinecap="round" />;
    case 'puff': return (<g fill={color}><path d="M124 140 Q130 64 200 62 Q270 64 276 140 Q240 96 200 112 Q160 96 124 140Z" /><circle cx={200} cy={52} r={30} /></g>);
    case 'spiky': return <path d="M120 156 L132 92 L156 112 L170 70 L194 102 L212 64 L230 102 L252 74 L262 112 L282 96 L280 156 Q250 108 200 106 Q150 108 120 156Z" fill={color} />;
    case 'long': return <path d="M118 210 Q104 70 200 62 Q296 70 282 210 Q276 120 200 104 Q124 120 118 210Z" fill={color} />;
    case 'bun': return (<g fill={color}><path d="M122 146 Q122 66 200 64 Q278 66 278 146 Q250 100 200 104 Q150 100 122 146Z" /><circle cx={200} cy={50} r={28} /></g>);
    case 'mohawk': return <path d="M184 120 L176 40 L196 70 L200 30 L208 68 L222 42 L218 120 Z" fill={color} />;
    case 'curly': return (<g fill={color}>{[[132, 120], [150, 88], [178, 70], [210, 66], [240, 78], [264, 104], [276, 134], [124, 150]].map(([x, y], i) =>
      <circle key={i} cx={x} cy={y} r={26} />)}</g>);
    case 'ponytail': return <path d="M122 146 Q122 66 200 64 Q278 66 278 146 Q250 100 200 104 Q150 100 122 146Z" fill={color} />;
    case 'side': return <path d="M120 150 Q116 66 204 62 Q284 66 280 132 Q230 84 168 108 Q140 120 120 150Z" fill={color} />;
    default: return <path d="M122 150 Q118 62 200 60 Q282 62 278 150 Q262 104 200 100 Q140 104 122 150Z" fill={color} />;   // short
  }
};

const Hat: React.FC<{kind: string; dark: string; accent: string; shirt: string}> = ({kind, dark, accent, shirt}) => {
  switch (kind) {
    case 'cap': return (<g><path d="M120 128 Q122 60 200 58 Q276 60 280 122 Z" fill={accent} /><path d="M262 118 Q320 112 336 128 Q300 138 262 132 Z" fill={shade(accent, 0.7)} />
      <circle cx={200} cy={60} r={7} fill={shade(accent, 0.7)} /></g>);
    case 'beanie': return (<g><path d="M118 132 Q118 50 200 48 Q282 50 282 132 Z" fill={accent} /><rect x={112} y={112} width={176} height={30} rx={12} fill={shade(accent, 0.75)} />
      <circle cx={200} cy={42} r={18} fill={shade(accent, 1.2)} /></g>);
    case 'hardhat': return (<g><path d="M124 120 Q126 46 200 44 Q274 46 276 120 Z" fill="#ffc21a" /><rect x={100} y={112} width={200} height={18} rx={8} fill="#e0a400" />
      <rect x={190} y={48} width={20} height={66} rx={8} fill="#ffd75e" /></g>);
    case 'police': return (<g><path d="M118 96 L132 52 L268 52 L282 96 Z" fill={dark} /><rect x={116} y={94} width={168} height={26} rx={8} fill={shade(dark, 1.4)} />
      <path d="M200 118 Q256 116 300 130 Q250 140 200 132 Z" fill="#111" /><path d="M200 60 l8 14 l15 2 l-11 10 l3 15 l-15 -8 l-15 8 l3 -15 l-11 -10 l15 -2 Z" fill="#ffd166" /></g>);
    case 'crown': return (<g><path d="M128 100 L128 40 L160 72 L200 28 L240 72 L272 40 L272 100 Z" fill="#ffd166" stroke="#b8860b" strokeWidth={5} strokeLinejoin="round" />
      {[160, 200, 240].map((x) => <circle key={x} cx={x} cy={88} r={8} fill={x === 200 ? '#ff4d6d' : '#5aa9ff'} />)}</g>);
    case 'tophat': return (<g><rect x={142} y={-10} width={116} height={110} rx={8} fill="#16161c" /><rect x={142} y={70} width={116} height={18} fill={accent} />
      <rect x={104} y={94} width={192} height={18} rx={9} fill="#16161c" /></g>);
    case 'headset': return (<g><path d="M120 150 Q118 58 200 56 Q282 58 280 150" stroke="#2a2f3e" strokeWidth={14} fill="none" />
      <rect x={104} y={130} width={30} height={52} rx={12} fill="#2a2f3e" /><rect x={266} y={130} width={30} height={52} rx={12} fill="#2a2f3e" />
      <path d="M282 176 Q282 214 236 206" stroke="#2a2f3e" strokeWidth={7} fill="none" /><circle cx={232} cy={206} r={9} fill={accent} /></g>);
    case 'chef': return (<g fill="#f7f8fb" stroke="#d5dae6" strokeWidth={4}><rect x={136} y={70} width={128} height={46} rx={8} />
      <circle cx={156} cy={52} r={32} /><circle cx={200} cy={36} r={38} /><circle cx={244} cy={52} r={32} /></g>);
    case 'cowboy': return (<g><path d="M146 98 Q144 30 200 34 Q256 30 254 98 Z" fill="#8a5a2b" /><path d="M200 40 L200 78" stroke="#6e4520" strokeWidth={6} />
      <path d="M86 104 Q200 70 314 104 Q300 122 200 112 Q100 122 86 104 Z" fill="#a86c35" /><rect x={146} y={86} width={108} height={12} fill="#3b2410" /></g>);
    case 'hood': return <path d="M106 220 Q92 60 200 46 Q308 60 294 220 L272 214 Q284 92 200 84 Q116 92 128 214 Z" fill={shirt} stroke={shade(shirt, 0.7)} strokeWidth={4} />;
    default: return null;
  }
};

// Eyes, brows and mouth for a mood. Eyes look towards the action (lx -1..1).
const Face: React.FC<{mood: string; f: number; lx: number; hair: string; face: string}> = ({mood, f, lx, hair, face}) => {
  const blink = f % 96 > 90 ? 0.12 : 1;
  const g = lx * 6;
  const shades = face === 'sunglasses';
  const eye = (cx: number) => {
    if (shades) return null;
    switch (mood) {
      case 'happy': case 'proud': return <path d={`M${cx - 14} 154 Q${cx} 136 ${cx + 14} 154`} stroke="#1d1d28" strokeWidth={6} fill="none" strokeLinecap="round" />;
      case 'strained': return <path d={cx < 200 ? `M${cx - 12} 140 L${cx + 10} 150 L${cx - 12} 160` : `M${cx + 12} 140 L${cx - 10} 150 L${cx + 12} 160`}
                                    stroke="#1d1d28" strokeWidth={6} fill="none" strokeLinecap="round" strokeLinejoin="round" />;
      case 'shocked': return <g><circle cx={cx} cy={148} r={19} fill="#fff" /><circle cx={cx + g} cy={148} r={6} fill="#1d1d28" /></g>;
      case 'excited': return <g><ellipse cx={cx} cy={150} rx={16} ry={18} fill="#fff" /><circle cx={cx + g} cy={152} r={10} fill="#1d1d28" />
        <circle cx={cx + g - 4} cy={147} r={4} fill="#fff" /></g>;
      case 'tired': case 'smug': return <g><ellipse cx={cx} cy={152} rx={14} ry={12} fill="#fff" /><circle cx={cx + g} cy={155} r={7} fill="#1d1d28" />
        <rect x={cx - 16} y={136} width={32} height={mood === 'tired' ? 16 : 13} fill="#00000000" /><path d={`M${cx - 16} ${mood === 'tired' ? 150 : 148} H${cx + 16}`} stroke="#1d1d28" strokeWidth={5} strokeLinecap="round" /></g>;
      default: return <g transform={`translate(0 ${150 * (1 - blink)}) scale(1 ${blink})`}>
        <ellipse cx={cx} cy={150} rx={14} ry={16} fill="#fff" /><circle cx={cx + 2 + g} cy={152} r={8} fill="#1d1d28" /></g>;
    }
  };
  const brows: Record<string, string> = {
    worried: 'M156 128 L184 118 M216 118 L244 128', angry: 'M156 116 L184 128 M216 128 L244 116',
    shocked: 'M154 110 Q170 100 184 110 M216 110 Q230 100 246 110', smug: 'M156 126 H184 M216 116 Q232 106 246 114',
    confused: 'M156 118 Q170 110 184 120 M216 128 H244', strained: 'M154 124 L184 130 M216 130 L246 124',
  };
  const mouths: Record<string, React.ReactNode> = {
    happy: <path d="M176 186 Q200 214 224 186 Z" fill="#5a2230" />, proud: <path d="M178 188 Q200 206 222 188" stroke="#5a2230" strokeWidth={6} fill="none" strokeLinecap="round" />,
    excited: <path d="M172 184 Q200 220 228 184 Z" fill="#5a2230" />, shocked: <ellipse cx={200} cy={196} rx={13} ry={17} fill="#5a2230" />,
    worried: <path d="M180 196 Q190 188 200 196 Q210 204 220 196" stroke="#5a2230" strokeWidth={6} fill="none" strokeLinecap="round" />,
    angry: <path d="M180 200 Q200 184 220 200" stroke="#5a2230" strokeWidth={7} fill="none" strokeLinecap="round" />,
    smug: <path d="M182 196 Q206 200 222 184" stroke="#5a2230" strokeWidth={6} fill="none" strokeLinecap="round" />,
    tired: <path d="M186 196 H214" stroke="#5a2230" strokeWidth={6} strokeLinecap="round" />,
    confused: <path d="M180 196 Q188 188 196 196 Q204 204 212 196 Q218 190 222 194" stroke="#5a2230" strokeWidth={6} fill="none" strokeLinecap="round" />,
    strained: <g><rect x={178} y={186} width={44} height={18} rx={5} fill="#fff" stroke="#5a2230" strokeWidth={4} /><line x1={178} y1={195} x2={222} y2={195} stroke="#5a2230" strokeWidth={3} /></g>,
  };
  return (
    <g>
      {eye(170)}{eye(230)}
      <path d={brows[mood] || 'M156 124 Q170 118 184 124 M216 124 Q230 118 244 124'} stroke={hair} strokeWidth={6} strokeLinecap="round" fill="none" />
      {face !== 'mask' ? (mouths[mood] || <path d="M182 190 Q200 202 218 190" stroke="#5a2230" strokeWidth={6} strokeLinecap="round" fill="none" />) : null}
      {mood === 'angry' ? <g><circle cx={152} cy={180} r={14} fill="#ff4d4d" opacity={0.35} /><circle cx={248} cy={180} r={14} fill="#ff4d4d" opacity={0.35} /></g> : null}
    </g>
  );
};

const FaceGear: React.FC<{kind: string; hair: string; accent: string}> = ({kind, hair, accent}) => {
  switch (kind) {
    case 'glasses': return (<g fill="rgba(255,255,255,0.12)" stroke="#1d1d28" strokeWidth={5}><circle cx={170} cy={150} r={23} /><circle cx={230} cy={150} r={23} />
      <path d="M193 148 Q200 142 207 148" fill="none" /></g>);
    case 'sunglasses': return (<g><path d="M140 136 H196 Q198 170 170 172 Q142 170 140 136 Z M204 136 H260 Q258 170 230 172 Q202 170 204 136 Z" fill="#0d0f16" />
      <path d="M196 140 H204" stroke="#0d0f16" strokeWidth={6} /><path d="M150 144 L164 144 M214 144 L228 144" stroke="#ffffff" strokeOpacity={0.5} strokeWidth={4} /></g>);
    case 'mask': return (<g><path d="M122 168 Q200 150 278 168 L270 208 Q240 252 200 262 Q160 252 130 208 Z" fill={accent} />
      {[[160, 196], [200, 214], [240, 196], [186, 236], [216, 236]].map(([x, y], i) => <circle key={i} cx={x} cy={y} r={5} fill="#ffffff" opacity={0.6} />)}</g>);
    case 'beard': return <path d="M120 160 Q124 246 200 256 Q276 246 280 160 Q262 214 200 214 Q138 214 120 160 Z" fill={hair} />;
    case 'moustache': return <path d="M170 184 Q186 170 200 180 Q214 170 230 184 Q214 188 200 184 Q186 188 170 184 Z" fill={hair} />;
    case 'monocle': return (<g><circle cx={230} cy={150} r={24} fill="rgba(255,255,255,0.15)" stroke="#d4af37" strokeWidth={5} />
      <path d="M252 162 Q262 220 240 260" stroke="#d4af37" strokeWidth={3} fill="none" /></g>);
    case 'eyepatch': return (<g><path d="M120 120 L284 176" stroke="#111" strokeWidth={5} /><ellipse cx={170} cy={150} rx={24} ry={22} fill="#111" /></g>);
    default: return null;
  }
};

export const Person: React.FC<{look?: PersonLook; color: string; height: number; f: number; pose?: string; mood?: string;
                                lookAt?: [number, number]; prop?: string | null; act?: number}> =
  ({look = {}, color, height, f, pose = 'talk', mood = 'calm', lookAt = [0, 0], prop = null, act = 999}) => {
  const outfit = look.outfit || 'tshirt';
  const build = look.build || 'average';
  const skin = SKIN[(look.skin ?? 1) % SKIN.length];
  const hairC = HAIR[(look.hair_color ?? 0) % HAIR.length];
  const pantsC = outfit === 'uniform' ? DARK[0] : outfit === 'overalls' ? '#3b5b92' : PANTS[(look.pants ?? 0) % PANTS.length];
  const dark = DARK[(look.dark ?? 0) % DARK.length];
  const shirt = color;
  const sleeve = outfit === 'suit' ? dark : outfit === 'labcoat' ? '#eef2f7' : outfit === 'uniform' ? DARK[0]
    : outfit === 'tank' ? skin : outfit === 'hivis' ? shade(shirt, 0.8) : shirt;
  const w = WIDTH[build] || 124;
  const p = personPose(pose, f);
  const shrug = p.shrug || 0;
  const half = w / 2;
  const sR: P = [200 + half - 12, 268 - shrug], sL: P = [200 - half + 12, 268 - shrug];
  const [eR, hR] = elbow(sR, p.r, 98, 92, 1);
  const [eL, hL] = elbow(sL, p.l, 98, 92, -1);
  const walk = p.walk || 0;
  const legX = Math.max(16, half - 40);
  const footR: P = [200 + legX + 5 + walk * 46, 668], footL: P = [200 - legX - 5 - walk * 46, 668];
  const lx = Math.max(-1, Math.min(1, lookAt[0] || p.look || 0));
  const rest = personPose(pose, 0).l;
  const backInFront = rest[0] > 200 - half + 20 && rest[0] < 200 + half + 2 && rest[1] > 246 && rest[1] < 478;
  const torso = {x: 200 - half, y: 246 - shrug, w, h: 232 + shrug, rx: build === 'round' ? 80 : 54};
  const limb = (a: P, b: P, c: P, col: string, width: number) => (
    <path d={`M${a[0]} ${a[1]} L${b[0]} ${b[1]} L${c[0]} ${c[1]}`} stroke={col} strokeWidth={width} strokeLinecap="round" strokeLinejoin="round" fill="none" />
  );
  const arm = (s: P, e: P, h: P) => <>{limb(s, e, h, sleeve, 36)}{outfit === 'labcoat' || outfit === 'suit'
    ? <circle cx={h[0]} cy={h[1]} r={12} fill={outfit === 'suit' ? '#f4f6fa' : shade(shirt, 1.0)} /> : null}<circle cx={h[0]} cy={h[1]} r={19} fill={skin} /></>;
  const body = (() => {
    const T = torso;
    const base = <rect x={T.x} y={T.y} width={T.w} height={T.h} rx={T.rx} />;
    switch (outfit) {
      case 'suit': return (<g><rect x={T.x} y={T.y} width={T.w} height={T.h} rx={T.rx} fill={dark} />
        <path d={`M184 ${T.y + 4} L200 ${T.y + 120} L216 ${T.y + 4} Z`} fill="#f4f6fa" />
        <path d={`M196 ${T.y + 18} L204 ${T.y + 18} L210 ${T.y + 100} L200 ${T.y + 116} L190 ${T.y + 100} Z`} fill={shirt} />
        <path d={`M176 ${T.y + 4} L200 ${T.y + 130} M224 ${T.y + 4} L200 ${T.y + 130}`} stroke={shade(dark, 1.6)} strokeWidth={5} />
        {[0, 1].map((i) => <circle key={i} cx={206} cy={T.y + 150 + i * 30} r={5} fill={shade(dark, 1.8)} />)}</g>);
      case 'labcoat': return (<g><rect x={T.x - 6} y={T.y} width={T.w + 12} height={T.h + 70} rx={T.rx} fill="#eef2f7" stroke="#c9d1de" strokeWidth={4} />
        <path d={`M186 ${T.y + 4} L200 ${T.y + 70} L214 ${T.y + 4} Z`} fill={shirt} />
        <path d={`M182 ${T.y + 4} L200 ${T.y + 110} L200 ${T.y + T.h + 64} M218 ${T.y + 4} L200 ${T.y + 110}`} stroke="#c9d1de" strokeWidth={5} fill="none" />
        <rect x={T.x + 14} y={T.y + 80} width={34} height={40} rx={6} fill="none" stroke="#c9d1de" strokeWidth={4} />
        <rect x={T.x + 22} y={T.y + 68} width={6} height={24} rx={3} fill="#5aa9ff" /><rect x={T.x + 32} y={T.y + 70} width={6} height={22} rx={3} fill="#ff4d6d" /></g>);
      case 'uniform': return (<g><rect x={T.x} y={T.y} width={T.w} height={T.h} rx={T.rx} fill={DARK[0]} />
        <path d={`M180 ${T.y + 4} L200 ${T.y + 40} L220 ${T.y + 4}`} stroke="#c9d6f0" strokeWidth={6} fill="none" />
        <rect x={T.x} y={T.y + T.h - 64} width={T.w} height={20} fill="#111" /><rect x={192} y={T.y + T.h - 66} width={18} height={24} rx={4} fill="#d4af37" />
        <path d={`M${T.x + 26} ${T.y + 70} l10 18 l20 3 l-15 14 l4 20 l-19 -10 l-19 10 l4 -20 l-15 -14 l20 -3 Z`} fill="#ffd166" />
        <line x1={200} y1={T.y + 40} x2={200} y2={T.y + T.h - 66} stroke="#c9d6f0" strokeWidth={3} strokeDasharray="2 22" strokeLinecap="round" /></g>);
      case 'hoodie': return (<g fill={shirt}>{base}<path d={`M${T.x + 18} ${T.y + 140} H${T.x + T.w - 18} L${T.x + T.w - 30} ${T.y + 196} H${T.x + 30} Z`} fill={shade(shirt, 0.8)} />
        <path d={`M188 ${T.y + 14} L184 ${T.y + 80} M212 ${T.y + 14} L216 ${T.y + 80}`} stroke="#f4f6fa" strokeWidth={5} strokeLinecap="round" />
        <path d={`M150 ${T.y + 6} Q200 ${T.y + 44} 250 ${T.y + 6}`} stroke={shade(shirt, 0.7)} strokeWidth={10} fill="none" /></g>);
      case 'jacket': return (<g><rect x={T.x} y={T.y} width={T.w} height={T.h} rx={T.rx} fill={shade(shirt, 1.25)} />
        <path d={`M${T.x} ${T.y + 40} Q${T.x} ${T.y} ${T.x + 40} ${T.y} L186 ${T.y} L178 ${T.y + T.h} L${T.x + 20} ${T.y + T.h} Q${T.x} ${T.y + T.h} ${T.x} ${T.y + T.h - 40} Z`} fill={dark} />
        <path d={`M${T.x + T.w} ${T.y + 40} Q${T.x + T.w} ${T.y} ${T.x + T.w - 40} ${T.y} L214 ${T.y} L222 ${T.y + T.h} L${T.x + T.w - 20} ${T.y + T.h} Q${T.x + T.w} ${T.y + T.h} ${T.x + T.w} ${T.y + T.h - 40} Z`} fill={dark} />
        <line x1={182} y1={T.y + 10} x2={176} y2={T.y + T.h - 10} stroke="#c0c6d4" strokeWidth={3} strokeDasharray="6 6" /></g>);
      case 'sweater': return (<g fill={shirt}>{base}{[0.42, 0.56].map((k) => <rect key={k} x={T.x} y={T.y + T.h * k} width={T.w} height={14} fill={shade(shirt, 1.35)} />)}
        <rect x={T.x + 4} y={T.y + T.h - 26} width={T.w - 8} height={22} rx={10} fill={shade(shirt, 0.8)} />
        <path d={`M176 ${T.y + 2} Q200 ${T.y + 30} 224 ${T.y + 2}`} stroke={shade(shirt, 0.75)} strokeWidth={10} fill="none" /></g>);
      case 'overalls': return (<g><rect x={T.x} y={T.y} width={T.w} height={T.h} rx={T.rx} fill={shirt} />
        <rect x={T.x + 18} y={T.y + 80} width={T.w - 36} height={T.h - 80} rx={14} fill="#3b5b92" />
        <path d={`M${T.x + 22} ${T.y + 84} L${T.x + 26} ${T.y + 4} M${T.x + T.w - 22} ${T.y + 84} L${T.x + T.w - 26} ${T.y + 4}`} stroke="#3b5b92" strokeWidth={14} />
        <circle cx={T.x + 26} cy={T.y + 92} r={6} fill="#d4af37" /><circle cx={T.x + T.w - 26} cy={T.y + 92} r={6} fill="#d4af37" />
        <rect x={185} y={T.y + 110} width={30} height={26} rx={4} fill="none" stroke="#5d7bb0" strokeWidth={4} /></g>);
      case 'dress': return (<g fill={shirt}><rect x={T.x + 6} y={T.y} width={T.w - 12} height={T.h - 60} rx={T.rx} />
        <path d={`M${T.x + 10} ${T.y + T.h - 90} L${T.x - 46} ${T.y + T.h + 90} Q200 ${T.y + T.h + 112} ${T.x + T.w + 46} ${T.y + T.h + 90} L${T.x + T.w - 10} ${T.y + T.h - 90} Z`} />
        <rect x={T.x + 6} y={T.y + T.h - 96} width={T.w - 12} height={14} fill={shade(shirt, 0.7)} /></g>);
      case 'tank': return (<g><rect x={T.x + 12} y={T.y + 24} width={T.w - 24} height={T.h - 24} rx={T.rx - 10} fill={shirt} />
        <path d={`M${T.x + 22} ${T.y + 30} L${T.x + 30} ${T.y} M${T.x + T.w - 22} ${T.y + 30} L${T.x + T.w - 30} ${T.y}`} stroke={shirt} strokeWidth={14} /></g>);
      case 'hivis': return (<g><rect x={T.x} y={T.y} width={T.w} height={T.h} rx={T.rx} fill={shade(shirt, 0.8)} />
        <path d={`M${T.x + 6} ${T.y + 10} H${T.x + T.w - 6} V${T.y + T.h - 10} H${T.x + 6} Z`} fill="#c6ff3d" opacity={0.95} />
        {[0.35, 0.62].map((k) => <rect key={k} x={T.x + 6} y={T.y + T.h * k} width={T.w - 12} height={16} fill="#e8edf5" />)}
        <path d={`M186 ${T.y + 4} L200 ${T.y + 40} L214 ${T.y + 4}`} fill={shade(shirt, 0.8)} /></g>);
      case 'cape': return (<g fill={shirt}>{base}<circle cx={200} cy={T.y + 92} r={30} fill="#ffd166" />
        <path d={`M186 ${T.y + 80} l14 -10 l14 10 l-14 26 Z`} fill="#ff4d6d" /></g>);
      default: return (<g fill={shirt}>{base}<path d={`M178 ${T.y + 4} Q200 ${T.y + 30} 222 ${T.y + 4}`} stroke={shade(shirt, 0.7)} strokeWidth={8} fill="none" /></g>);
    }
  })();
  const hat = look.hat || 'none';
  const hair = look.hair || 'short';
  const face = look.face || 'none';
  return (
    <svg viewBox="-40 -20 480 720" height={height} style={{overflow: 'visible'}}>
      <ellipse cx={200} cy={690} rx={120 - (p.bounce || 0)} ry={14} fill="rgba(0,0,0,0.28)" />
      <g transform={`translate(0 ${-(p.bounce || 0)})`}>
        {outfit === 'cape' ? <path d={`M${200 - half} ${torso.y + 10} L${120 - half} 640 Q200 670 ${280 + half} 640 L${200 + half} ${torso.y + 10} Z`} fill="#c2253f" /> : null}
        {outfit === 'hoodie' && hat !== 'hood' ? <path d="M130 250 Q120 200 160 196 L240 196 Q280 200 270 250 Z" fill={shade(shirt, 0.85)} /> : null}
        {/* legs */}
        {limb([200 - legX, 462], [200 - legX - 2 - walk * 20, 566], footL, pantsC, 40)}
        {limb([200 + legX, 462], [200 + legX + 2 + walk * 20, 566], footR, pantsC, 40)}
        <ellipse cx={footL[0] - 8} cy={footL[1] + 8} rx={34} ry={15} fill="#1a1a22" />
        <ellipse cx={footR[0] + 8} cy={footR[1] + 8} rx={34} ry={15} fill="#1a1a22" />
        {!backInFront ? arm(sL, eL, hL) : null}
        {body}
        {backInFront ? arm(sL, eL, hL) : null}
        {arm(sR, eR, hR)}
        {prop ? <Prop kind={prop} at={hR} f={f} /> : null}
        {/* head */}
        <g transform={`rotate(${(p.tilt || 0) + lx * 3} 200 236)`}>
          {hat !== 'hood' ? <Hair style={hair} color={hairC} back /> : null}
          <rect x={186} y={214 - shrug} width={28} height={36} rx={10} fill={skin} />
          <circle cx={200} cy={150} r={build === 'round' ? 86 : 82} fill={skin} />
          <ellipse cx={120} cy={158} rx={10} ry={16} fill={shade(skin, 0.9)} />
          {face === 'beard' ? <FaceGear kind="beard" hair={hairC} accent={color} /> : null}
          {hat !== 'hood' ? <Hair style={hair} color={hairC} /> : null}
          <circle cx={156} cy={182} r={12} fill="#ff7b7b" opacity={0.25} />
          <circle cx={244} cy={182} r={12} fill="#ff7b7b" opacity={0.25} />
          <path d="M204 160 Q214 172 204 178" stroke={shade(skin, 0.75)} strokeWidth={5} fill="none" strokeLinecap="round" />
          <Face mood={mood} f={f} lx={lx} hair={hairC} face={face} />
          {face !== 'beard' ? <FaceGear kind={face} hair={hairC} accent={outfit === 'hoodie' ? '#1b1d26' : shade(color, 0.6)} /> : null}
          <Hat kind={hat} dark={dark} accent={shade(color, 1.1)} shirt={shirt} />
        </g>
      </g>
    </svg>
  );
};
