import React from 'react';
import {arm, hands, Prop} from './Robot';
import {shade} from './heroes';

// Cartoon animals standing up like mascots, so they act like everyone else: the robot's poses move their arms
// (paws, wings, flippers), they hold props, look at the action, and show moods on their faces.
// Species and coat come from video/stage.py (random_look). Same 360x560 box as the robot, facing right.

type P = [number, number];
export type AnimalLook = {species?: string; coat?: number};

export const COATS: Record<string, string[]> = {
  cat: ['#f2a65a', '#9aa3b5', '#3a3a42', '#f4efe6', '#c7864a'],
  dog: ['#c98b4f', '#f0d9b5', '#5a4636', '#e9e4dc', '#8c6f52'],
  bird: ['#5aa9ff', '#ff6b6b', '#ffd23f', '#7bd389', '#b388ff'],
  mouse: ['#a9a9b3', '#d9cbb8', '#7a6a5c', '#f0ecec'],
  bear: ['#7a5236', '#3e2c22', '#f0ece4', '#a8743f'],
  fox: ['#f07c2a', '#d9622b', '#b9b9c3', '#e8c07a'],
  penguin: ['#1e2433', '#2a3550'],
  rabbit: ['#f2f0ea', '#c9a27e', '#8e8e96', '#5b4a3e'],
};

// Eyes and mouth for a mood, cartoon-style (black eyes). Shared with the living objects (Creature.tsx).
export const CartoonFace: React.FC<{mood: string; f: number; lx: number; eyes: [P, P]; mouth: P; size?: number; ink?: string;
                                    googly?: boolean; noMouth?: boolean}> =
  ({mood, f, lx, eyes, mouth, size = 1, ink = '#14141c', googly = false, noMouth = false}) => {
  const blink = f % 100 > 94 ? 0.15 : 1;
  const g = lx * 5 * size;
  const eye = ([x, y]: P, left: boolean) => {
    const r = 13 * size;
    const white = googly ? <circle cx={x} cy={y} r={r * 1.9} fill="#ffffff" stroke={ink} strokeWidth={3 * size} /> : null;
    switch (mood) {
      case 'happy': case 'proud': return <g>{googly ? null : null}<path d={`M${x - r} ${y + r * 0.4} Q${x} ${y - r} ${x + r} ${y + r * 0.4}`} stroke={ink} strokeWidth={6 * size} fill="none" strokeLinecap="round" /></g>;
      case 'strained': return <path d={left ? `M${x - r} ${y - r} L${x + r * 0.8} ${y} L${x - r} ${y + r}` : `M${x + r} ${y - r} L${x - r * 0.8} ${y} L${x + r} ${y + r}`}
                                    stroke={ink} strokeWidth={6 * size} fill="none" strokeLinecap="round" strokeLinejoin="round" />;
      case 'shocked': return <g><circle cx={x} cy={y} r={r * 1.7} fill="#ffffff" stroke={ink} strokeWidth={3 * size} /><circle cx={x + g} cy={y} r={r * 0.45} fill={ink} /></g>;
      case 'confused': return left ? <g>{white}<circle cx={x + g} cy={y} r={r * 1.1} fill={ink} /></g> : <g>{white}<circle cx={x + g} cy={y} r={r * 0.55} fill={ink} /></g>;
      case 'excited': return <g>{white}<ellipse cx={x + g} cy={y} rx={r * 1.05} ry={r * 1.25} fill={ink} /><circle cx={x + g - r * 0.35} cy={y - r * 0.45} r={r * 0.38} fill="#fff" />
        <circle cx={x + g + r * 0.3} cy={y + r * 0.3} r={r * 0.18} fill="#fff" /></g>;
      case 'tired': case 'smug': return <g>{white}<ellipse cx={x + g} cy={y + r * 0.3} rx={r * 0.9} ry={r * 0.6} fill={ink} />
        <path d={`M${x - r * 1.2} ${y - r * 0.15} H${x + r * 1.2}`} stroke={ink} strokeWidth={5 * size} strokeLinecap="round" /></g>;
      default: return <g>{white}<g transform={`translate(0 ${y * (1 - blink)}) scale(1 ${blink})`}>
        <ellipse cx={x + g} cy={y} rx={r * 0.85} ry={r * 1.1} fill={ink} /><circle cx={x + g - r * 0.3} cy={y - r * 0.4} r={r * 0.3} fill="#fff" /></g></g>;
    }
  };
  const [mx, my] = mouth;
  const s = size;
  const brow = (left: boolean) => {
    const [x, y] = left ? eyes[0] : eyes[1];
    const up = y - 26 * s;
    if (mood === 'angry') return <path d={left ? `M${x - 16 * s} ${up - 6 * s} L${x + 14 * s} ${up + 6 * s}` : `M${x - 14 * s} ${up + 6 * s} L${x + 16 * s} ${up - 6 * s}`} stroke={ink} strokeWidth={6 * s} strokeLinecap="round" />;
    if (mood === 'worried') return <path d={left ? `M${x - 16 * s} ${up + 6 * s} L${x + 14 * s} ${up - 6 * s}` : `M${x - 14 * s} ${up - 6 * s} L${x + 16 * s} ${up + 6 * s}`} stroke={ink} strokeWidth={6 * s} strokeLinecap="round" />;
    if (mood === 'smug' && !left) return <path d={`M${x - 14 * s} ${up} Q${x} ${up - 14 * s} ${x + 16 * s} ${up - 4 * s}`} stroke={ink} strokeWidth={5 * s} fill="none" strokeLinecap="round" />;
    return null;
  };
  const mouths: Record<string, React.ReactNode> = {
    happy: <path d={`M${mx - 20 * s} ${my} Q${mx} ${my + 30 * s} ${mx + 20 * s} ${my} Z`} fill="#5a2230" />,
    excited: <path d={`M${mx - 24 * s} ${my - 2 * s} Q${mx} ${my + 38 * s} ${mx + 24 * s} ${my - 2 * s} Z`} fill="#5a2230" />,
    shocked: <ellipse cx={mx} cy={my + 8 * s} rx={11 * s} ry={15 * s} fill="#5a2230" />,
    angry: <path d={`M${mx - 18 * s} ${my + 12 * s} Q${mx} ${my - 4 * s} ${mx + 18 * s} ${my + 12 * s}`} stroke={ink} strokeWidth={6 * s} fill="none" strokeLinecap="round" />,
    worried: <path d={`M${mx - 18 * s} ${my + 6 * s} Q${mx - 9 * s} ${my - 2 * s} ${mx} ${my + 6 * s} Q${mx + 9 * s} ${my + 14 * s} ${mx + 18 * s} ${my + 6 * s}`} stroke={ink} strokeWidth={5 * s} fill="none" strokeLinecap="round" />,
    smug: <path d={`M${mx - 16 * s} ${my + 6 * s} Q${mx + 6 * s} ${my + 12 * s} ${mx + 20 * s} ${my - 6 * s}`} stroke={ink} strokeWidth={5 * s} fill="none" strokeLinecap="round" />,
    tired: <path d={`M${mx - 12 * s} ${my + 6 * s} H${mx + 12 * s}`} stroke={ink} strokeWidth={5 * s} strokeLinecap="round" />,
    strained: <g><rect x={mx - 20 * s} y={my - 2 * s} width={40 * s} height={16 * s} rx={4 * s} fill="#fff" stroke={ink} strokeWidth={4 * s} /><line x1={mx - 20 * s} y1={my + 6 * s} x2={mx + 20 * s} y2={my + 6 * s} stroke={ink} strokeWidth={3 * s} /></g>,
    confused: <path d={`M${mx - 18 * s} ${my + 6 * s} Q${mx - 9 * s} ${my - 2 * s} ${mx} ${my + 6 * s} Q${mx + 9 * s} ${my + 14 * s} ${mx + 18 * s} ${my + 2 * s}`} stroke={ink} strokeWidth={5 * s} fill="none" strokeLinecap="round" />,
    proud: <path d={`M${mx - 16 * s} ${my} Q${mx} ${my + 18 * s} ${mx + 16 * s} ${my}`} stroke={ink} strokeWidth={5 * s} fill="none" strokeLinecap="round" />,
  };
  return (
    <g>
      {eye(eyes[0], true)}{eye(eyes[1], false)}{brow(true)}{brow(false)}
      {noMouth ? null : (mouths[mood] || <path d={`M${mx - 14 * s} ${my} Q${mx - 7 * s} ${my + 9 * s} ${mx} ${my} Q${mx + 7 * s} ${my + 9 * s} ${mx + 14 * s} ${my}`}
                                                stroke={ink} strokeWidth={5 * s} fill="none" strokeLinecap="round" />)}
    </g>
  );
};

export const Animal: React.FC<{look?: AnimalLook; height: number; f: number; pose?: string; mood?: string;
                                lookAt?: [number, number]; prop?: string | null; act?: number}> =
  ({look = {}, height, f, pose = 'talk', mood = 'calm', lookAt = [0, 0], prop = null, act = 999}) => {
  const species = COATS[look.species || ''] ? look.species as string : 'cat';
  const coats = COATS[species];
  const fur = coats[(look.coat ?? 0) % coats.length];
  const dark = shade(fur, 0.65);
  const bellyC = species === 'penguin' ? '#f4f6fa' : species === 'fox' || species === 'rabbit' ? '#fbf6ee' : shade(fur, 1.3);
  const beak = '#ffa62b';
  const h = hands(pose, f, act);
  const bounce = (h.hop || 0) + (mood === 'tired' ? 0 : Math.abs(Math.sin(f / 16)) * 5);
  const wag = Math.sin(f / (mood === 'happy' || mood === 'excited' ? 3 : 9)) * (mood === 'happy' || mood === 'excited' ? 18 : 8);
  const sR: P = [252, 300], sL: P = [108, 300];
  const [eR, hR] = arm(sR, h.r, 80, 78, 1);
  const [eL, hL] = arm(sL, h.l, 80, 78, -1);
  const lx = Math.max(-1, Math.min(1, lookAt[0]));
  const winged = species === 'bird' || species === 'penguin';
  const limb = (a: P, b: P, c: P) => (
    <g>
      <path d={`M${a[0]} ${a[1]} L${b[0]} ${b[1]} L${c[0]} ${c[1]}`} stroke={winged ? dark : fur} strokeWidth={winged ? 34 : 30} strokeLinecap="round" strokeLinejoin="round" fill="none" />
      {winged ? null : <circle cx={c[0]} cy={c[1]} r={19} fill={bellyC} stroke={dark} strokeWidth={3} />}
    </g>
  );
  const rest = arm(sL, hands(pose, 0, 999).l, 80, 78, -1)[1];
  const backInFront = rest[0] > 100 && rest[0] < 260 && rest[1] > 260 && rest[1] < 460;
  const tail = (() => {
    switch (species) {
      case 'cat': return <path d={`M110 420 Q40 400 50 320 Q56 270 ${84 + wag} 250`} stroke={fur} strokeWidth={24} fill="none" strokeLinecap="round" />;
      case 'dog': return <path d={`M104 410 Q70 370 ${76 + wag} 330`} stroke={fur} strokeWidth={26} fill="none" strokeLinecap="round" />;
      case 'mouse': return <path d={`M110 450 Q20 470 40 380 Q54 320 ${30 + wag} 290`} stroke="#e8a5b0" strokeWidth={8} fill="none" strokeLinecap="round" />;
      case 'fox': return (<g transform={`rotate(${wag / 2} 110 430)`}><path d="M110 430 Q20 440 30 330 Q60 360 120 380 Z" fill={fur} />
        <path d="M48 352 Q26 340 30 330 Q40 362 70 366 Z" fill="#fbf6ee" /></g>);
      case 'rabbit': return <circle cx={96} cy={420} r={26} fill="#fbf6ee" />;
      case 'bird': return <path d={`M104 420 L40 ${460 + wag / 2} L60 420 L30 ${420 + wag / 2} L104 400 Z`} fill={dark} />;
      case 'bear': return <circle cx={92} cy={420} r={16} fill={dark} />;
      default: return null;
    }
  })();
  const ears = (() => {
    switch (species) {
      case 'cat': case 'fox': return (<g>{[[96, 112, 104, 18, 154, 70], [264, 112, 256, 18, 206, 70]].map(([a, b, c, d, e, g2], i) => (
        <g key={i}><path d={`M${a} ${b} L${c} ${d} L${e} ${g2} Z`} fill={fur} />
          <path d={`M${a + (i ? -8 : 8)} ${b - 10} L${c} ${d + 24} L${e + (i ? 12 : -12)} ${g2 + 6} Z`} fill={species === 'fox' ? '#2a1d16' : '#ffb3c1'} opacity={species === 'fox' ? 0.8 : 1} /></g>))}</g>);
      case 'dog': return (<g fill={dark}><ellipse cx={92} cy={150} rx={30} ry={64} transform="rotate(18 92 150)" /><ellipse cx={268} cy={150} rx={30} ry={64} transform="rotate(-18 268 150)" /></g>);
      case 'mouse': return (<g>{[96, 264].map((x) => <g key={x}><circle cx={x} cy={70} r={52} fill={fur} /><circle cx={x} cy={70} r={32} fill="#ffb3c1" /></g>)}</g>);
      case 'bear': return (<g>{[110, 250].map((x) => <g key={x}><circle cx={x} cy={78} r={30} fill={fur} /><circle cx={x} cy={78} r={16} fill={dark} /></g>)}</g>);
      case 'rabbit': return (<g>{[[140, -6], [220, 6]].map(([x, r]) => <g key={x} transform={`rotate(${r + Math.sin(f / 22 + x) * 4} ${x} 80)`}>
        <ellipse cx={x} cy={-10} rx={26} ry={92} fill={fur} /><ellipse cx={x} cy={-6} rx={13} ry={72} fill="#ffb3c1" /></g>)}</g>);
      case 'bird': return <path d="M170 64 Q160 20 182 4 Q178 36 196 26 Q186 50 200 60 Z" fill={dark} />;
      default: return null;
    }
  })();
  const headFace = (() => {
    const eyes: [P, P] = [[150, 150], [214, 150]];
    if (species === 'bird' || species === 'penguin') {
      return (<g>{species === 'penguin' ? <path d="M108 150 Q110 92 180 92 Q250 92 252 150 Q250 220 180 226 Q110 220 108 150 Z" fill="#f4f6fa" /> : null}
        <CartoonFace mood={mood} f={f} lx={lx} eyes={eyes} mouth={[190, 198]} noMouth />
        <path d={mood === 'shocked' || mood === 'excited' || mood === 'happy' ? 'M170 178 L232 186 L172 196 Z M172 198 L224 206 L174 212 Z' : 'M168 176 L236 192 L168 206 Z'} fill={beak} /></g>);
    }
    const muzzle = species === 'dog' || species === 'bear' ? <ellipse cx={192} cy={194} rx={52} ry={38} fill={bellyC} />
      : species === 'fox' ? <g fill="#fbf6ee"><ellipse cx={194} cy={200} rx={48} ry={30} /><ellipse cx={120} cy={186} rx={26} ry={20} /><ellipse cx={262} cy={186} rx={26} ry={20} /></g> : null;
    const nose = <ellipse cx={194} cy={species === 'dog' || species === 'bear' ? 180 : 178} rx={species === 'dog' || species === 'bear' ? 16 : 10} ry={species === 'dog' || species === 'bear' ? 11 : 8}
                          fill={species === 'mouse' || species === 'rabbit' || species === 'cat' ? '#ff8fa3' : '#1d1d24'} />;
    const whiskers = species === 'cat' || species === 'mouse' || species === 'rabbit' ? <g stroke={shade(fur, 0.5)} strokeWidth={3} opacity={0.7}>
      <path d="M120 184 L72 176 M120 194 L74 198 M260 184 L306 176 M260 194 L304 198" /></g> : null;
    return (<g>{muzzle}{whiskers}<CartoonFace mood={mood} f={f} lx={lx} eyes={eyes} mouth={[194, 200]} />{nose}
      {species === 'rabbit' ? <rect x={186} y={204} width={16} height={14} rx={3} fill="#fff" stroke="#d5d0c4" strokeWidth={2} /> : null}
      {species === 'dog' && (mood === 'happy' || mood === 'excited') ? <path d="M196 214 Q196 246 210 246 Q222 244 216 214 Z" fill="#ff7a8a" /> : null}</g>);
  })();
  return (
    <svg viewBox="-40 -40 440 620" height={height} style={{overflow: 'visible'}}>
      <ellipse cx={180} cy={548} rx={110 - bounce} ry={14} fill="rgba(0,0,0,0.3)" />
      <g transform={`translate(0 ${-bounce}) rotate(${h.lean || 0} 180 540)`}>
        {tail}
        {/* legs */}
        {species === 'bird' ? <g stroke={beak} strokeWidth={8} strokeLinecap="round" fill="none"><path d="M156 450 L150 526 M150 526 L126 534 M150 526 L164 538 M204 450 L210 526 M210 526 L234 534 M210 526 L196 538" /></g>
          : <g><rect x={128} y={430} width={38} height={92} rx={18} fill={species === 'penguin' ? '#1e2433' : fur} /><rect x={194} y={430} width={38} height={92} rx={18} fill={species === 'penguin' ? '#1e2433' : fur} />
            <ellipse cx={142} cy={524} rx={32} ry={15} fill={species === 'penguin' ? beak : dark} /><ellipse cx={218} cy={524} rx={32} ry={15} fill={species === 'penguin' ? beak : dark} /></g>}
        {!backInFront ? limb(sL, eL, hL) : null}
        <ellipse cx={180} cy={360} rx={species === 'bear' ? 108 : 94} ry={112} fill={fur} />
        <ellipse cx={180} cy={378} rx={species === 'bear' ? 68 : 58} ry={80} fill={bellyC} />
        {backInFront ? limb(sL, eL, hL) : null}
        {limb(sR, eR, hR)}
        {prop ? <Prop kind={prop} at={hR} f={f} turn={h.propTurn} /> : null}
        <g transform={`rotate(${(h.tilt || 0) + lx * 4} 180 250)`}>
          {ears}
          <circle cx={180} cy={150} r={species === 'mouse' ? 86 : 94} fill={fur} />
          {headFace}
        </g>
      </g>
    </svg>
  );
};
