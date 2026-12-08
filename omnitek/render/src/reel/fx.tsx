import React from 'react';
import {AbsoluteFill, interpolate, spring} from 'remotion';
import {Theme, rgb} from '../theme';

// Drama: impacts, bursts, stamps, glitches, a spotlight, mood lighting, big
// slammed words and speed lines. Timings match voice/sfx.py (effects land 6
// frames into their beat, where the sounds are).

const clamp = {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'} as const;
export const FX_AT = 6;

// Per-actor motion for slam / shake / glitch (applied to the actor's wrapper).
export const actorFx = (types: string[], local: number) => {
  let dx = 0, scale = 1, opacity = 1, filter = '';
  const t = local - FX_AT;
  if (types.includes('slam')) {
    if (t < 0) { scale = 2.6; opacity = 0; }
    else if (t < 7) { scale = interpolate(t, [0, 7], [2.6, 0.92]); opacity = interpolate(t, [0, 3], [0, 1], clamp); }
    else scale = 1 + Math.sin((t - 7) / 2.2) * 0.08 * Math.exp(-(t - 7) / 7);
  }
  if (types.includes('shake') && t >= 0 && t < 45) dx = Math.sin(t * 1.9) * 16 * (1 - t / 45);
  if (types.includes('glitch') && t >= 0) {
    if (t < 30) { dx = (Math.sin(t * 7.3) > 0.4 ? 1 : -1) * ((t * 37) % 19); filter = `hue-rotate(${(t * 47) % 360}deg) saturate(2)`; }
    else { filter = 'grayscale(1) brightness(0.7)'; opacity = 0.7; }
  }
  return {dx, scale, opacity, filter, glitching: types.includes('glitch') && t >= 0 && t < 30};
};

// Screen shake after impacts.
export const screenShake = (state: any, local: number) => {
  const hits = (state.fx || []).some((f: any) => f.type === 'slam' || f.type === 'stamp') || state.bigtext;
  const t = local - FX_AT - 6;
  if (!hits || t < 0 || t > 20) return {x: 0, y: 0};
  const k = 22 * Math.exp(-t / 5);
  return {x: Math.sin(t * 2.7) * k, y: Math.cos(t * 3.1) * k * 0.7};
};

// Confetti + shockwave from a point (world coordinates).
export const Burst: React.FC<{x: number; y: number; local: number; colors: string[]}> = ({x, y, local, colors}) => {
  const t = local - FX_AT;
  if (t < 0 || t > 60) return null;
  return (
    <>
      <div style={{position: 'absolute', left: x - 20 - t * 14, top: y - 20 - t * 14, width: 40 + t * 28, height: 40 + t * 28, borderRadius: '50%',
                   border: `${Math.max(1, 14 - t / 2)}px solid ${colors[0]}`, opacity: Math.max(0, 1 - t / 22)}} />
      {Array.from({length: 30}).map((_, i) => {
        const a = (i / 30) * Math.PI * 2 + (i % 3) * 0.3;
        const v = 18 + (i % 5) * 6;
        const px = x + Math.cos(a) * v * t * 0.9;
        const py = y + Math.sin(a) * v * t * 0.9 + 0.5 * 1.1 * t * t;
        return <div key={i} style={{position: 'absolute', left: px, top: py, width: i % 2 ? 22 : 14, height: i % 2 ? 12 : 22, borderRadius: 3,
                                    background: colors[i % colors.length], transform: `rotate(${t * (i % 2 ? 23 : -17) + i * 20}deg)`,
                                    opacity: Math.max(0, 1 - t / 60)}} />;
      })}
    </>
  );
};

export const Stamp: React.FC<{x: number; y: number; mark: string; local: number; fps: number; t: Theme}> = ({x, y, mark, local, t: theme}) => {
  const t = local - FX_AT;
  if (t < 0) return null;
  const s = t < 6 ? interpolate(t, [0, 6], [3.2, 0.9]) : 1 + Math.sin((t - 6) / 2) * 0.06 * Math.exp(-(t - 6) / 6);
  const yes = mark !== 'no';
  const c = yes ? theme.good : theme.bad;
  return (
    <div style={{position: 'absolute', left: x - 110, top: y - 110, width: 220, height: 220, borderRadius: '50%', border: `14px solid ${c}`,
                 display: 'flex', alignItems: 'center', justifyContent: 'center', transform: `scale(${s}) rotate(-14deg)`,
                 opacity: interpolate(t, [0, 3], [0, 1], clamp), background: `${c}22`, boxShadow: `0 0 60px ${c}88`}}>
      <svg width={130} height={130} viewBox="0 0 100 100">
        {yes ? <path d="M18 54 L40 74 L84 26" stroke={c} strokeWidth={16} fill="none" strokeLinecap="round" strokeLinejoin="round" />
             : <path d="M22 22 L78 78 M78 22 L22 78" stroke={c} strokeWidth={16} strokeLinecap="round" />}
      </svg>
    </div>
  );
};

// Darkness everywhere except a pool of light (screen coordinates).
export const Spotlight: React.FC<{x: number; y: number; r: number; local: number; out?: boolean}> = ({x, y, r, local, out}) => {
  const a = out ? interpolate(local, [0, 12], [1, 0], clamp) : interpolate(local, [FX_AT, FX_AT + 12], [0, 1], clamp);
  if (a <= 0) return null;
  return (
    <AbsoluteFill style={{background: `radial-gradient(circle ${r}px at ${x}px ${y}px, transparent 0, transparent 70%, rgba(0,0,0,0.5) 100%)`, opacity: a}}>
      <div style={{position: 'absolute', left: x - r * 0.6, top: -40, width: r * 1.2, height: y + 40,
                   background: 'linear-gradient(180deg, rgba(255,255,255,0.12), rgba(255,255,255,0.02))',
                   clipPath: 'polygon(40% 0, 60% 0, 100% 100%, 0 100%)'}} />
    </AbsoluteFill>
  );
};

// Mood: a faint, steady tint at the edges of the frame that eases in over a second.
// (No pulsing: a flashing red pulse read as a glitch in review, 2026-12-01.)
export const MoodLight: React.FC<{from: string; to: string; local: number; frame: number; t: Theme}> = ({from, to, local, t}) => {
  const mix = interpolate(local, [0, 36], [0, 1], clamp);
  const colors: Record<string, string> = {danger: rgb(t.bad), success: rgb(t.good)};
  const layer = (mood: string, alpha: number) => {
    if (!colors[mood] || alpha <= 0) return null;
    return <AbsoluteFill key={mood} style={{background: `radial-gradient(ellipse 120% 100% at center, transparent 60%, rgba(${colors[mood]},0.14) 100%)`, opacity: alpha}} />;
  };
  return <>{layer(from, 1 - mix)}{layer(to, from === to ? 1 : mix)}</>;
};

// Big slammed words: brand display font, white with a thick outline drawn OUTSIDE the letters
// (a second copy behind with a wide stroke), so the letters stay clean.
export const BigText: React.FC<{text: string; local: number; frames: number; t: Theme; top?: number; size?: number}> =
  ({text, local, frames, t, top = 120, size = 140}) => {
  const at = local - 4;
  if (at < 0) return null;
  // Fit the phone's width (owner, 2026-12-08: the hook's words ran off both edges): shrink long words to fit, and
  // slam in from a smaller overshoot on a narrow screen so the first frames aren't cut off either.
  const room = top > 150 ? 960 : 1700;
  size = Math.min(size, room / Math.max(1, text.length * 0.6));
  const wide = size * text.length * 0.6;                   // about how wide the words are, settled
  const from = top > 150 ? Math.max(1.0, Math.min(1.6, 1040 / Math.max(1, wide))) : 2.6;
  const s = at < 6 ? interpolate(at, [0, 6], [from, 0.95]) : 1 + Math.sin((at - 6) / 2.3) * 0.04 * Math.exp(-(at - 6) / 8);
  const out = interpolate(local, [Math.min(frames - 8, 70), Math.min(frames, 82)], [1, 0], clamp);
  const base: React.CSSProperties = {fontFamily: t.display, fontSize: size, fontWeight: 700, letterSpacing: 1, whiteSpace: 'nowrap', lineHeight: 1};
  return (
    <AbsoluteFill style={{alignItems: 'center', justifyContent: 'flex-start', paddingTop: top, pointerEvents: 'none'}}>
      <div style={{position: 'relative', transform: `scale(${s * (0.85 + 0.15 * out)}) rotate(-2deg)`,
                   opacity: out * interpolate(at, [0, 2], [0, 1], clamp)}}>
        <div style={{...base, position: 'absolute', inset: 0, color: t.bg, WebkitTextStroke: `26px ${t.bg}`,
                     filter: 'drop-shadow(0 14px 24px rgba(0,0,0,0.55))'}}>{text}</div>
        <div style={{...base, position: 'absolute', inset: 0, color: t.accent2, WebkitTextStroke: `14px ${t.accent2}`}}>{text}</div>
        <div style={{...base, position: 'relative', color: '#ffffff'}}>{text}</div>
      </div>
    </AbsoluteFill>
  );
};

export const SpeedLines: React.FC<{speed: number; dirX: number; frame: number}> = ({speed, dirX, frame}) => {
  const a = interpolate(speed, [25, 90], [0, 0.75], clamp);
  if (a <= 0) return null;
  return (
    <AbsoluteFill style={{pointerEvents: 'none', opacity: a}}>
      {Array.from({length: 26}).map((_, i) => {
        const y = (i * 41.3 + (frame * 13) % 41) % 1080;
        const len = 180 + ((i * 97) % 380);
        const x = ((i * 173 - frame * 90 * Math.sign(dirX || 1)) % 2300 + 2300) % 2300 - 200;
        return <div key={i} style={{position: 'absolute', left: x, top: y, width: len, height: 3 + (i % 3), borderRadius: 3,
                                    background: 'linear-gradient(90deg, transparent, rgba(255,255,255,0.8), transparent)'}} />;
      })}
    </AbsoluteFill>
  );
};

export const popSpring = (local: number, fps: number, delay: number) => spring({frame: local - delay, fps, config: {damping: 11, stiffness: 120}});

// Finishing pass over the whole frame: a soft vignette and fine film grain, so flat
// vector colours read as one graded picture. The grain is one small SVG noise tile
// (drawn once by the browser) shifted every frame.
const GRAIN = `url("data:image/svg+xml;utf8,${encodeURIComponent(
  '<svg xmlns="http://www.w3.org/2000/svg" width="240" height="240"><filter id="n"><feTurbulence type="fractalNoise" baseFrequency="0.9" numOctaves="2" stitchTiles="stitch"/><feColorMatrix values="0 0 0 0 1  0 0 0 0 1  0 0 0 0 1  0 0 0 0.55 0"/></filter><rect width="240" height="240" filter="url(#n)"/></svg>')}")`;
export const Grade: React.FC<{frame: number}> = ({frame}) => (
  <AbsoluteFill style={{pointerEvents: 'none'}}>
    <AbsoluteFill style={{background: 'radial-gradient(ellipse 75% 70% at 50% 50%, transparent 60%, rgba(0,0,0,0.32) 100%)'}} />
    <AbsoluteFill style={{backgroundImage: GRAIN, backgroundPosition: `${(frame * 73) % 240}px ${(frame * 151) % 240}px`,
                          opacity: 0.045, mixBlendMode: 'overlay'}} />
  </AbsoluteFill>
);
