import React from 'react';
import {AbsoluteFill, interpolate} from 'remotion';
import {Theme} from '../theme';

// Backdrops: a themed "set" behind each area of the stage, in depth layers
// that move at different speeds with the camera (parallax). Everything is
// soft, dim and blurred, so it fills the frame without pulling the eye
// away from the things in front.

type Cam = {x: number; y: number; zoom: number};

// Places drawn for this story (video/objects.py, kind "scene"): {library name: svg}, from the composition's props.
export const ScenesContext = React.createContext<Record<string, string>>({});

// A drawn place behind the stage: slow parallax drift and a gentle push-in, dimmed and softened a touch so the
// characters in front stay the subject.
const DrawnScene: React.FC<{svg: string; cam: Cam; frame: number; opacity: number}> = ({svg, cam, frame, opacity}) => {
  const html = svg.replace('<svg ', '<svg width="100%" height="100%" preserveAspectRatio="xMidYMid slice" ');
  const zoom = 1.08 + Math.sin(frame / 260) * 0.02;
  const dx = Math.sin(frame / 300) * 30 - ((cam.x * 0.03 * cam.zoom) % 1920) * 0;
  const dy = -cam.y * 0.02;
  return (
    <AbsoluteFill style={{opacity}}>
      <div style={{position: 'absolute', inset: 0, transform: `translate(${dx}px, ${dy}px) scale(${zoom})`, filter: 'blur(0.6px) saturate(0.92)'}}
           dangerouslySetInnerHTML={{__html: html}} />
      <AbsoluteFill style={{background: 'linear-gradient(180deg, rgba(5,10,20,0.08), rgba(5,10,20,0.3))'}} />
    </AbsoluteFill>
  );
};

// Deterministic randomness, so every frame draws the same set.
const rng = (seed: number) => () => {
  seed |= 0; seed = (seed + 0x6d2b79f5) | 0;
  let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
  t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
  return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
};

const TILE = 3840;          // each far layer is a 3840px strip that repeats sideways

const cache: Record<string, any> = {};
const layout = (name: string) => {
  if (cache[name]) return cache[name];
  const r = rng(name.length * 977 + name.charCodeAt(0) * 13);
  let out: any = {};
  if (name === 'datacenter') {
    out.racks = Array.from({length: 26}).map((_, i) => ({x: i * 150 + r() * 30, h: 260 + r() * 340, w: 110 + r() * 30,
      leds: Array.from({length: 10}).map(() => ({y: r(), on: r()}))}));
  } else if (name === 'city') {
    out.blocks = Array.from({length: 34}).map((_, i) => ({x: i * 115 + r() * 20, h: 180 + r() * 520, w: 90 + r() * 60, antenna: r() > 0.7,
      wins: Array.from({length: 14}).map(() => ({x: r(), y: r(), p: r()}))}));
  } else if (name === 'circuit') {
    out.traces = Array.from({length: 34}).map(() => {
      let x = r() * TILE, y = 80 + r() * 900;
      const pts: number[][] = [[x, y]];
      for (let k = 0; k < 4; k++) {
        if (k % 2) y += (r() - 0.5) * 420; else x += 120 + r() * 420;
        pts.push([x, y]);
      }
      return {pts, p: r()};
    });
    out.chips = Array.from({length: 9}).map(() => ({x: r() * TILE, y: 120 + r() * 800, s: 90 + r() * 120}));
  } else if (name === 'lab') {
    out.shelves = Array.from({length: 12}).map((_, i) => ({x: i * 330 + r() * 40, y: 260 + r() * 260,
      items: Array.from({length: 5}).map(() => ({k: Math.floor(r() * 3), h: 50 + r() * 70, w: 34 + r() * 30}))}));
    out.screens = Array.from({length: 7}).map((_, i) => ({x: i * 560 + r() * 200, y: 120 + r() * 120, w: 220 + r() * 120}));
  } else {
    out.stars = Array.from({length: 220}).map(() => ({x: r() * TILE, y: r() * 1080, s: 1 + r() * 3, p: r()}));
    out.planets = [{x: TILE * 0.18, y: 220, r: 140}, {x: TILE * 0.66, y: 820, r: 260}];
  }
  cache[name] = out;
  return out;
};

const Far: React.FC<{name: string; frame: number; tint: string; glow: string}> = ({name, frame, tint, glow}) => {
  const L = layout(name);
  if (name === 'datacenter') return (
    <svg width={TILE} height={1080}>
      {L.racks.map((k: any, i: number) => (
        <g key={i}>
          <rect x={k.x} y={1080 - 330 - k.h} width={k.w} height={k.h} rx={8} fill={tint} />
          {k.leds.map((l: any, j: number) => (
            <circle key={j} cx={k.x + 16 + (j % 3) * 14} cy={1080 - 330 - k.h + 20 + l.y * (k.h - 40)} r={3}
                    fill={glow} opacity={(Math.sin(frame / 9 + l.on * 40) + 1) / 2 > 0.6 ? 0.9 : 0.15} />
          ))}
        </g>
      ))}
    </svg>
  );
  if (name === 'city') return (
    <svg width={TILE} height={1080}>
      {L.blocks.map((b: any, i: number) => (
        <g key={i}>
          <rect x={b.x} y={1080 - 300 - b.h} width={b.w} height={b.h} fill={tint} />
          {b.antenna ? <rect x={b.x + b.w / 2 - 2} y={1080 - 300 - b.h - 60} width={4} height={60} fill={tint} /> : null}
          {b.wins.map((w: any, j: number) => (
            <rect key={j} x={b.x + 8 + w.x * (b.w - 24)} y={1080 - 300 - b.h + 14 + w.y * (b.h - 40)} width={8} height={11}
                  fill={glow} opacity={Math.sin(frame / 70 + w.p * 30) > -0.2 ? 0.55 : 0.05} />
          ))}
        </g>
      ))}
    </svg>
  );
  if (name === 'circuit') return (
    <svg width={TILE} height={1080}>
      {L.traces.map((t: any, i: number) => {
        const d = t.pts.map((p: number[], k: number) => `${k ? 'L' : 'M'}${p[0]} ${p[1]}`).join(' ');
        return (
          <g key={i}>
            <path d={d} stroke={tint} strokeWidth={6} fill="none" strokeLinejoin="round" />
            <circle cx={t.pts[0][0]} cy={t.pts[0][1]} r={10} fill="none" stroke={tint} strokeWidth={5} />
            <circle cx={t.pts[t.pts.length - 1][0]} cy={t.pts[t.pts.length - 1][1]} r={10} fill="none" stroke={tint} strokeWidth={5} />
            <path d={d} stroke={glow} strokeWidth={6} fill="none" strokeDasharray="40 2400" strokeDashoffset={-((frame * 6 + t.p * 2400) % 2440)} opacity={0.8} />
          </g>
        );
      })}
      {L.chips.map((c: any, i: number) => <rect key={i} x={c.x} y={c.y} width={c.s} height={c.s} rx={12} fill="none" stroke={tint} strokeWidth={8} />)}
    </svg>
  );
  if (name === 'lab') return (
    <svg width={TILE} height={1080}>
      {L.screens.map((s: any, i: number) => (
        <g key={`s${i}`}>
          <rect x={s.x} y={s.y} width={s.w} height={s.w * 0.6} rx={14} fill={tint} />
          {[0, 1, 2].map((k) => <rect key={k} x={s.x + 20} y={s.y + 24 + k * 30} width={(s.w - 40) * (0.4 + 0.5 * ((Math.sin(frame / 40 + i + k) + 1) / 2))}
                                       height={10} rx={5} fill={glow} opacity={0.45} />)}
        </g>
      ))}
      {L.shelves.map((sh: any, i: number) => (
        <g key={i}>
          <rect x={sh.x} y={sh.y} width={280} height={10} fill={tint} />
          {sh.items.map((it: any, j: number) => {
            const x = sh.x + 14 + j * 54;
            return it.k === 0 ? <rect key={j} x={x} y={sh.y - it.h} width={it.w} height={it.h} rx={6} fill={tint} />
              : it.k === 1 ? <path key={j} d={`M${x + 10} ${sh.y - it.h} h${it.w - 20} v${it.h * 0.4} l10 ${it.h * 0.6} h${-it.w} l10 ${-it.h * 0.6} z`} fill={tint} />
              : <circle key={j} cx={x + it.w / 2} cy={sh.y - it.w / 2} r={it.w / 2} fill={tint} />;
          })}
        </g>
      ))}
    </svg>
  );
  return (
    <svg width={TILE} height={1080}>
      {L.stars.map((s: any, i: number) => <circle key={i} cx={s.x} cy={s.y} r={s.s} fill="#ffffff" opacity={0.25 + 0.5 * ((Math.sin(frame / 25 + s.p * 50) + 1) / 2)} />)}
      {L.planets.map((p: any, i: number) => (
        <g key={i}>
          <circle cx={p.x} cy={p.y} r={p.r} fill={tint} />
          <ellipse cx={p.x} cy={p.y} rx={p.r * 1.7} ry={p.r * 0.32} fill="none" stroke={glow} strokeOpacity={0.35} strokeWidth={8} />
        </g>
      ))}
    </svg>
  );
};

const Floor: React.FC<{cam: Cam; color: string; glow: string; frame: number}> = ({cam, color, glow}) => {   // color: grid lines, glow: horizon
  const horizon = 690;
  const shift = (cam.x * 0.5 * cam.zoom) % 160;
  return (
    <svg width={1920} height={1080} style={{position: 'absolute', left: 0, top: 0}}>
      <defs>
        <linearGradient id="floorFade" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor={color} stopOpacity={0} /><stop offset="1" stopColor={color} stopOpacity={0.55} />
        </linearGradient>
        <linearGradient id="hzGlow" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor={glow} stopOpacity={0} /><stop offset="0.5" stopColor={glow} stopOpacity={0.12} /><stop offset="1" stopColor={glow} stopOpacity={0} />
        </linearGradient>
      </defs>
      <rect x={0} y={horizon - 90} width={1920} height={180} fill="url(#hzGlow)" />
      {Array.from({length: 25}).map((_, i) => {
        const x = -1200 + i * 160 - shift;
        return <line key={`v${i}`} x1={960 + (x - 960) * 0.18} y1={horizon} x2={x * 1.8 - 960 * 0.8} y2={1080} stroke="url(#floorFade)" strokeWidth={2} />;
      })}
      {Array.from({length: 9}).map((_, i) => {
        const k = i / 8;
        const y = horizon + Math.pow(k, 2.2) * (1080 - horizon);
        return <line key={`h${i}`} x1={0} y1={y} x2={1920} y2={y} stroke={color} strokeOpacity={0.06 + k * 0.26} strokeWidth={2} />;
      })}
    </svg>
  );
};

const SetLayer: React.FC<{name: string; cam: Cam; frame: number; t: Theme; opacity: number}> = ({name: asked, cam, frame, t, opacity}) => {
  const scenes = React.useContext(ScenesContext);
  if (opacity <= 0) return null;
  let name = asked;
  if (name.startsWith('scene:')) {                     // "scene:<name>|<standard set to fall back to>"
    const [place, fallback] = name.slice(6).split('|');
    if (scenes[place]) return <DrawnScene svg={scenes[place]} cam={cam} frame={frame} opacity={opacity} />;
    name = fallback || 'circuit';
  }
  // Steel-blue silhouettes with soft lights: they fill the frame but stay quieter than the subjects.
  const tint = `${t.haze}66`;
  const glow = t.glow;
  const par = 0.12;
  const ox = (((-cam.x * par * cam.zoom) % TILE) + TILE) % TILE - TILE;
  return (
    <AbsoluteFill style={{opacity}}>
      <div style={{position: 'absolute', left: ox, top: -cam.y * 0.04, display: 'flex', filter: 'blur(3px)', opacity: 0.65}}>
        <Far name={name} frame={frame} tint={tint} glow={glow} />
        <Far name={name} frame={frame} tint={tint} glow={glow} />
      </div>
      {name !== 'space' ? <Floor cam={cam} color={t.haze} glow={t.accent} frame={frame} /> : null}
    </AbsoluteFill>
  );
};

export const Backdrop: React.FC<{t: Theme; cam: Cam; frame: number; mood: string; set: string; prevSet?: string; local: number}> =
  ({t, cam, frame, mood, set, prevSet, local}) => {
  const glow = t.glow;            // quiet steel-blue light; mood is only a faint edge tint (fx.tsx)
  const mix = prevSet && prevSet !== set ? interpolate(local, [0, 30], [0, 1], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'}) : 1;
  return (
    <AbsoluteFill style={{background: `radial-gradient(ellipse at 50% 35%, ${t.bg2}, ${t.bg} 75%)`, overflow: 'hidden'}}>
      {/* drifting light: big soft blobs and slow diagonal beams */}
      {[0, 1, 2].map((i) => {
        const x = 300 + i * 650 + Math.sin(frame / (140 + i * 40) + i) * 160 - ((cam.x * 0.06 * cam.zoom) % 600);
        const y = 260 + i * 180 + Math.cos(frame / (170 + i * 30)) * 90;
        return <div key={i} style={{position: 'absolute', left: x - 380, top: y - 380, width: 760, height: 760, borderRadius: '50%',
                                    background: `radial-gradient(circle, ${i === 1 ? t.accent2 + '14' : t.haze + '30'}, transparent 65%)`}} />;
      })}
      {[0, 1].map((i) => (
        <div key={`beam${i}`} style={{position: 'absolute', left: 200 + i * 900 + Math.sin(frame / 200 + i * 2) * 120, top: -200, width: 260, height: 1500,
                                      background: 'linear-gradient(180deg, rgba(255,255,255,0.07), transparent 75%)', transform: 'rotate(18deg)', filter: 'blur(8px)'}} />
      ))}
      {/* a soft pool of brand light behind the middle of the stage, so subjects separate from the set */}
      <AbsoluteFill style={{background: `radial-gradient(ellipse 42% 48% at 50% 48%, ${t.accent}12, transparent 70%)`}} />
      <SetLayer name={prevSet || set} cam={cam} frame={frame} t={t} opacity={prevSet && prevSet !== set ? 1 - mix : 0} />
      <SetLayer name={set} cam={cam} frame={frame} t={t} opacity={mix} />
      {/* dust in the light */}
      {Array.from({length: 22}).map((_, i) => {
        const x = ((i * 389 - cam.x * cam.zoom * (0.2 + (i % 3) * 0.07)) % 2100 + 2100) % 2100 - 90;
        const y = (((i * 241 - frame * (0.4 + (i % 4) * 0.2)) % 1200) + 1200) % 1200 - 60;
        return <div key={i} style={{position: 'absolute', left: x, top: y, width: 4 + (i % 4) * 3, height: 4 + (i % 4) * 3, borderRadius: '50%',
                                    background: glow, opacity: 0.12 + (i % 3) * 0.05}} />;
      })}
      <AbsoluteFill style={{background: 'radial-gradient(ellipse at center, transparent 55%, rgba(0,0,0,0.55) 100%)'}} />
    </AbsoluteFill>
  );
};

// Out-of-focus shapes IN FRONT of the stage (drawn last, very faint), for depth.
export const ForegroundBokeh: React.FC<{cam: Cam; frame: number; t: Theme}> = ({cam, frame, t}) => (
  <AbsoluteFill style={{pointerEvents: 'none'}}>
    {[0, 1, 2, 3].map((i) => {
      const x = ((i * 640 - cam.x * cam.zoom * 1.35) % 2600 + 2600) % 2600 - 340;
      const y = i % 2 ? 960 + Math.sin(frame / 90 + i) * 30 : -60 + Math.cos(frame / 80 + i) * 30;
      const s = 220 + (i % 3) * 90;
      return <div key={i} style={{position: 'absolute', left: x, top: y - s / 2, width: s, height: s, borderRadius: '50%',
                                  background: i % 2 ? t.accent : t.accent2, opacity: 0.07, filter: 'blur(28px)'}} />;
    })}
  </AbsoluteFill>
);
