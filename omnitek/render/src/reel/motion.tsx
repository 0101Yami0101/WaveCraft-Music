import React from 'react';
import {Theme} from '../theme';
import {Icon} from '../motion/icons';
import {Thing} from './heroes';
import {Flow, kindOf, seedOf} from './flow';

// The action grammar's verbs, animated (video/motions.py writes them; owner, 2026-12-07: every sentence acted out,
// "actual interactivity and animated actions"). Each motion plays inside its window of the sentence ("at" and
// "dur", 0-1). Two parts:
//   bodyMotion()  what a verb does to the thing itself (tilts, spins, jumps, recoils...), applied by ActorView;
//   MotionLayer   what appears between things (streams, sprays, rain, impact stars, shards, poofs, bubbles).
// Held things ride in their holder's hand (handPoint), placed by liveActors.

export type Motion = {type: string; id: string; by?: string; to?: string; into?: string; stuff?: string; color?: string;
                      text?: string; turns?: number; times?: number; around?: string; with?: string; dir?: string; side?: string; level?: number;
                      label?: string; style?: string; n?: number; ease?: string; again?: boolean; at: number; dur: number};
type Box = {x: number; y: number; w: number; h: number; kind: string; icon: string; color: string; facing?: number};

const clamp01 = (v: number) => Math.max(0, Math.min(1, v));
const ease = (t: number) => (t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2);
const lerp = (a: number, b: number, t: number) => a + (b - a) * t;

// How each motion moves (owner, 2026-12-08: "interpolations should match what it's saying: bouncy where needed,
// other kinds where needed, not the same everywhere"). A motion's "ease" (video/motions.py EASES) picks one; unset,
// its verb's natural one (VERB_EASE).
const bounceOut = (p: number) => {
  const n = 7.5625, d = 2.75;
  if (p < 1 / d) return n * p * p;
  if (p < 2 / d) { const q = p - 1.5 / d; return n * q * q + 0.75; }
  if (p < 2.5 / d) { const q = p - 2.25 / d; return n * q * q + 0.9375; }
  const q = p - 2.625 / d; return n * q * q + 0.984375;
};
export const EASES: Record<string, (p: number) => number> = {
  smooth: ease,
  slow: (p) => 0.5 - 0.5 * Math.cos(Math.PI * clamp01(p)),
  snap: (p) => 1 - Math.pow(1 - clamp01(p), 5),
  accelerate: (p) => clamp01(p) * clamp01(p),
  decelerate: (p) => 1 - Math.pow(1 - clamp01(p), 3),
  linear: (p) => clamp01(p),
  bounce: (p) => bounceOut(clamp01(p)),
  elastic: (p) => { const q = clamp01(p); return q === 0 || q === 1 ? q : Math.pow(2, -10 * q) * Math.sin((q * 10 - 0.75) * (2 * Math.PI) / 3) + 1; },
};
const VERB_EASE: Record<string, string> = {spin: 'smooth', float: 'slow', fly: 'decelerate', orbit: 'linear', open: 'decelerate',
  close: 'snap', push: 'decelerate', launch: 'accelerate', force: 'decelerate', scan: 'linear', walk: 'smooth', throw: 'accelerate'};
const easeOf = (m: Motion) => EASES[m.ease || ''] || EASES[VERB_EASE[m.type] || 'smooth'];
const unit = (dir?: string): [number, number] => (dir === 'left' ? [-1, 0] : dir === 'up' ? [0, -1] : dir === 'down' ? [0, 1] : [1, 0]);

// How far a fallen thing sits below its place (Reel.tsx liveActors keeps it there in later sentences).
export const sinkOf = (h: number) => Math.min(140, h * 0.25);
const hash = (s: string) => [...s].reduce((a, c) => (a * 31 + c.charCodeAt(0)) >>> 0, 7);

export const windowOf = (m: Motion, frames: number) => {
  const start = Math.round(m.at * frames), end = Math.max(start + 8, Math.round((m.at + m.dur) * frames));
  return {start, end};
};
export const progress = (m: Motion, local: number, frames: number) => {
  const {start, end} = windowOf(m, frames);
  return clamp01((local - start) / (end - start));
};
const started = (m: Motion, local: number, frames: number) => local >= windowOf(m, frames).start;

// Where a character's front hand is (the "hold"/"pour" poses put it forward at chest height), in stage units.
export const handPoint = (c: Box) => {
  const body = c.h - 70;
  const facing = c.facing ?? 1;
  return {x: c.x + (facing < 0 ? -1 : 1) * body * 0.215, y: c.y - c.h / 2 + body * 0.55};
};

// The visual middle of a thing (icons sit a little above their box's centre, over their name tag).
const middle = (b: Box) => (b.kind === 'character' ? {x: b.x, y: b.y - b.h * 0.08} : {x: b.x, y: b.y - 34});
const top = (b: Box) => {
  const m = middle(b);
  const d = b.kind === 'character' ? b.h * 0.4 : Math.min(b.w, b.h - 70) * 0.41;
  return {x: m.x, y: m.y - d};
};

// ---------------------------------------------------------------- what a verb does to the thing itself
// turn: how far a drawn thing's spinning parts (wheels, fans, rotors) have turned, in degrees. They only turn while
// the thing is moving or working (rolling, flying, blowing), and stop where they are when it stops.
export type BodyMotion = {dx: number; dy: number; rot: number; sx: number; sy: number; hidden: boolean; glow: string | null;
                          pose?: string; open: number; turn: number};

// Degrees per frame the spinning parts turn while a verb plays (sign: clockwise = rolling to the right).
const TURNING: Record<string, number> = {fly: 16, run: 14, launch: 26, orbit: 8, emit: 20, absorb: 20, open: 12};

export const bodyMotion = (motions: Motion[], id: string, local: number, frames: number, live: Record<string, Box>,
                           wasOpen: boolean, isOpen: boolean): BodyMotion => {
  const out: BodyMotion = {dx: 0, dy: 0, rot: 0, sx: 1, sy: 1, hidden: false, glow: null, open: isOpen ? 1 : 0, turn: 0};
  for (const m of motions) {
    const p = progress(m, local, frames);
    const on = started(m, local, frames);
    const wave = Math.sin(Math.PI * p);
    const me = live[id];
    if (m.id === id && on && TURNING[m.type]) {           // frames it has been going (it stops turning when it ends)
      const {start, end} = windowOf(m, frames);
      const sign = m.dir === 'left' ? -1 : 1;
      out.turn += sign * TURNING[m.type] * (Math.min(local, end) - start);
    }
    if (m.id === id && on) {
      switch (m.type) {
        case 'spin': out.rot += (m.turns || 1) * 360 * easeOf(m)(p); break;
        case 'jump': {
          const k = (m.times || 1) * Math.PI * p;
          out.dy -= Math.abs(Math.sin(k)) * 130 * (1 - p * 0.3);
          const land = Math.abs(Math.cos(k)) > 0.92 && p > 0.05 && p < 1 ? 0.12 : 0;
          out.sy *= 1 - land; out.sx *= 1 + land;
          break;
        }
        case 'wobble': out.sx *= 1 + 0.14 * Math.sin(p * Math.PI * 7) * (1 - p); out.sy *= 1 - 0.14 * Math.sin(p * Math.PI * 7) * (1 - p); break;
        case 'float': out.dy -= 150 * easeOf(m)(Math.min(1, p * 2.5)) - Math.sin(local / 7) * 10 * Math.min(1, p * 3); break;
        case 'flip': out.sx *= Math.cos(p * Math.PI * 2); break;
        case 'squash': out.sy *= 1 - 0.45 * wave; out.sx *= 1 + 0.35 * wave; break;
        case 'grow': case 'shrink': { const pop = 0.16 * wave; out.sx *= 1 + pop; out.sy *= 1 + pop; break; }
        case 'pour': {                                       // tip towards the target, hold it there, tip back at the end
          if (me?.kind === 'character') { out.pose = 'pour'; break; }   // a character pours from a jug in its hand instead
          const target = m.into && live[m.into];
          const dir = target && me ? Math.sign(target.x - me.x) || 1 : 1;
          const tilt = p < 0.2 ? ease(p / 0.2) : p > 0.9 ? 1 - ease((p - 0.9) / 0.1) : 1;
          out.rot += dir * 78 * tilt;
          out.dy -= 40 * tilt;
          break;
        }
        case 'emit': out.sx *= 1 + 0.06 * Math.sin(local * 1.7) * (1 - p); out.sy *= 1 - 0.06 * Math.sin(local * 1.7) * (1 - p); break;
        case 'glow': out.glow = m.color || '#ffd166'; break;
        case 'open': out.open = easeOf(m)(p); if (me && me.kind !== 'character') { out.rot -= 6 * wave; } break;
        case 'close': out.open = 1 - easeOf(m)(p); break;
        case 'break':
          if (p < 0.25) { out.dx += Math.sin(local * 3.3) * 10 * (p / 0.25); out.rot += Math.sin(local * 2.1) * 4; }
          else out.hidden = true;
          break;
        case 'transform': { const s = 1 - 0.7 * wave; out.sx *= s; out.sy *= s; out.rot += 20 * wave; break; }
        case 'hit': case 'push': {
          const by = m.by && live[m.by];
          const dir = by && me ? Math.sign(me.x - by.x) || 1 : 1;
          if (m.type === 'hit') {
            const k = p > 0.45 ? Math.exp(-(p - 0.45) * 8) * Math.cos((p - 0.45) * 30) : 0;
            out.dx += dir * 70 * k; out.rot += dir * 14 * k;
          } else {
            const k = p > 0.4 ? easeOf(m)((p - 0.4) / 0.6) : 0;
            out.dx += dir * 260 * k; out.rot += dir * 10 * Math.sin(Math.PI * k);
            out.turn += dir * 260 * k * 1.4;                 // pushed along: its wheels roll as far as it slides
          }
          break;
        }
        case 'walk': case 'run': {
          const target = m.to && live[m.to];
          if (target) {
            const dir = Math.sign(target.x - me.x) || 1;
            const k = easeOf(m)(p);
            out.dx += dir * Math.min(760, Math.abs(target.x - me.x) * 0.92) * k;
            out.rot += dir * 5 * Math.sin(Math.PI * p);
            out.sx *= 1 + 0.045 * Math.sin(local * 2.2);
            out.sy *= 1 - 0.06 * Math.sin(local * 2.2);
            out.dy += -Math.abs(Math.sin(local * 2.2)) * 18;
          }
          out.pose = 'walk';
          break;
        }
        case 'reach': out.pose = 'point'; out.dx += Math.sin(Math.PI * p) * 22; break;
        case 'point': out.pose = 'point'; break;
        case 'talk': out.pose = 'talk'; out.sx *= 1 + 0.025 * Math.sin(local * 2.8); break;
        case 'think': out.pose = 'think'; break;
        case 'throw': out.pose = 'throw'; out.rot += Math.sin(Math.PI * p) * 8; break;
        case 'merge': out.sx *= 1 + 0.12 * Math.sin(Math.PI * p); out.sy *= 1 - 0.1 * Math.sin(Math.PI * p); break;
        case 'split': out.sx *= 1 + 0.08 * Math.sin(Math.PI * p); out.sy *= 1 - 0.08 * Math.sin(Math.PI * p); break;
        case 'explode': out.sx *= 1 + 0.25 * Math.sin(Math.PI * p); out.sy *= 1 + 0.25 * Math.sin(Math.PI * p); break;
        case 'scramble': out.rot += Math.sin(local * 4.5) * 3; out.sx *= 1 + 0.06 * Math.sin(local * 5.1); break;
        case 'collide': {
          const other = m.with && live[m.with];
          if (other && me) {
            const dx = other.x - me.x, dy = other.y - me.y;
            const k = easeOf(m)(Math.min(1, p * 1.45)) * (p < 0.82 ? 1 : (1 - p) / 0.18);
            out.dx += dx * 0.18 * k; out.dy += dy * 0.12 * k;
            out.rot += Math.sin(p * Math.PI) * (dx < 0 ? -10 : 10);
            out.sx *= 1 + 0.08 * Math.sin(p * Math.PI); out.sy *= 1 - 0.08 * Math.sin(p * Math.PI);
          }
          break;
        }
        case 'force': {                                   // it gives a little in the force's direction, then holds
          const [ux, uy] = unit(m.dir);
          const k = easeOf(m)(Math.min(1, p * 1.6)) * (p > 0.85 ? (1 - p) / 0.15 : 1);
          out.dx += ux * 26 * k; out.dy += uy * 26 * k; out.rot += ux * 4 * k;
          break;
        }
        default: break;
      }
    }
    if (m.type === 'fall' && m.id === id && me) {
      // Pulled down from where it is (owner, 2026-12-08: it used to snap up first, then drop): it falls the way
      // gravity pulls, squashes as it lands, bounces a little and STAYS down (Reel.tsx keeps a fallen thing low).
      // Before its moment it waits in place; a thing already down only gives a small bump.
      if (m.again) {
        if (on) out.dy -= 46 * Math.sin(Math.PI * p) * (1 - p);
      } else {
        const sink = sinkOf(me.h);
        const custom = m.ease && m.ease !== 'bounce' ? EASES[m.ease] : null;
        let d = 0, hit = 0;
        if (custom) d = custom(p);
        else {
          const land = 0.62;
          if (p < land) d = Math.pow(p / land, 2);
          else {
            const q = (p - land) / (1 - land);
            d = 1 - Math.abs(Math.sin(q * Math.PI * 2)) * 0.12 * (1 - q);
            hit = Math.max(0, 1 - q * 4);
          }
        }
        out.dy -= sink * (1 - d);
        out.sy *= 1 - 0.14 * hit; out.sx *= 1 + 0.1 * hit;
      }
    }
    if (m.by === id && on && (m.type === 'hit' || m.type === 'push')) {       // the one doing it lunges in
      const target = live[m.id];
      const dir = target && me ? Math.sign(target.x - me.x) || 1 : 1;
      const k = m.type === 'hit' ? Math.sin(Math.PI * Math.min(1, p / 0.55)) : Math.sin(Math.PI * Math.min(1, p / 0.75));
      out.dx += dir * 90 * k * (p < (m.type === 'hit' ? 0.55 : 0.75) ? 1 : 0);
      out.pose = m.type === 'hit' ? 'throw' : 'point';
    }
    if (m.type === 'run' && m.id === id && on && p < 1) out.pose = 'walk';
    if (m.id === id && on && me) {
      if (m.type === 'fly') {                              // a cartoon flight: leans in, surges forward, bobs
        const [ux, uy] = unit(m.dir);
        const k = easeOf(m)(Math.min(1, p * 1.5));
        out.dx += ux * 70 * k; out.dy += uy * 70 * k + Math.sin(local / 5) * 8;
        out.rot += ux * 10 * k;
      } else if (m.type === 'orbit' && m.around && live[m.around]) {
        const c = middle(live[m.around]);
        const rx = Math.max(live[m.around].w * 0.75, 240), ry = rx * 0.32;
        const a = (m.turns || 1) * Math.PI * 2 * easeOf(m)(p) - Math.PI / 2;
        const here = middle(me);
        const k = Math.min(1, p * 6) * (p > 0.92 ? (1 - p) / 0.08 : 1);         // eases onto the orbit and back off
        out.dx += (c.x + Math.cos(a) * rx - here.x) * k;
        out.dy += (c.y + Math.sin(a) * ry - here.y) * k;
        out.sx *= 1 - 0.25 * Math.max(0, -Math.sin(a)) * k; out.sy *= 1 - 0.25 * Math.max(0, -Math.sin(a)) * k;   // farther = smaller
      } else if (m.type === 'launch') {
        const k = p < 0.15 ? 0 : easeOf(m)((p - 0.15) / 0.85);
        out.dy -= 1500 * k; out.dx += Math.sin(local * 2.3) * 6 * (p < 0.15 ? p / 0.15 : 1 - k);
      }
    }
  }
  if (wasOpen && !motions.some((m) => (m.type === 'open' || m.type === 'close') && m.id === id)) out.open = isOpen ? 1 : 0;
  return out;
};

// ---------------------------------------------------------------- particles
const DROP = (c: string, s: number) => <svg width={s} height={s * 1.3} viewBox="0 0 20 26"><path d="M10 0 Q20 14 10 26 Q0 14 10 0Z" fill={c} /></svg>;
const Glyph: React.FC<{stuff: string; color?: string; size: number; seed: number; age: number}> = ({stuff, color, size, seed, age}) => {
  const palette = ['#ff4d6d', '#ffd166', '#2ee6a6', '#5aa9ff', '#c792ff', '#ff9f43'];
  switch (stuff) {
    case 'drops': return DROP(color || '#5aa9ff', size);
    case 'sparks': return <div style={{width: size * 1.2, height: size * 0.25, borderRadius: size, background: color || '#ffd166', boxShadow: `0 0 ${size}px ${color || '#ffd166'}`}} />;
    case 'smoke': case 'dust': return <div style={{width: size * (1 + age * 0.06), height: size * (1 + age * 0.06), borderRadius: '50%',
                                                   background: color || (stuff === 'dust' ? '#b08a5a' : '#c9d2e0'), opacity: 0.55, filter: 'blur(3px)'}} />;
    case 'bubbles': return <div style={{width: size, height: size, borderRadius: '50%', border: `3px solid ${color || '#bfe9ff'}`, background: 'rgba(255,255,255,0.15)'}} />;
    case 'bits': return <div style={{fontFamily: 'monospace', fontWeight: 900, fontSize: size, color: color || '#2ee6a6', textShadow: '0 0 8px #2ee6a6'}}>{seed % 2}</div>;
    case 'coins': return <div style={{width: size, height: size, borderRadius: '50%', background: 'radial-gradient(circle at 35% 30%, #fff3b0, #ffbe3d 55%, #b8860b)', border: '3px solid #8a6200'}} />;
    case 'cash': return <div style={{width: size * 1.6, height: size * 0.8, borderRadius: 4, background: '#5cc982', border: '3px solid #2d7a48'}} />;
    case 'hearts': return <svg width={size} height={size} viewBox="0 0 24 22"><path d="M12 21 C-4 10 4 -3 12 5 C20 -3 28 10 12 21Z" fill={color || '#ff4d6d'} /></svg>;
    case 'notes': return <div style={{fontSize: size * 1.3, color: color || '#ffffff', fontWeight: 900}}>{seed % 2 ? '♪' : '♫'}</div>;
    case 'stars': return <svg width={size} height={size} viewBox="0 0 40 40"><path d="M20 0 L25 14 L40 15 L28 25 L32 40 L20 31 L8 40 L12 25 L0 15 L15 14Z" fill={color || '#ffd166'} /></svg>;
    case 'confetti': return <div style={{width: size * 0.5, height: size, background: color || palette[seed % palette.length], borderRadius: 2, transform: `rotate(${seed * 37 + age * 12}deg)`}} />;
    case 'fire': return <svg width={size} height={size * 1.3} viewBox="0 0 20 26"><path d="M10 0 Q22 12 16 20 Q12 26 10 26 Q2 26 3 17 Q4 10 10 0Z" fill={color || '#ff7a2b'} /><path d="M10 9 Q16 16 13 21 Q10 25 7 21 Q5 16 10 9Z" fill="#ffd166" /></svg>;
    case 'snow': return <div style={{width: size * 0.6, height: size * 0.6, borderRadius: '50%', background: '#ffffff', boxShadow: '0 0 6px #fff'}} />;
    case 'zaps': return <svg width={size} height={size * 1.4} viewBox="0 0 20 28"><path d="M12 0 L2 16 H9 L6 28 L18 10 H11Z" fill={color || '#ffd166'} /></svg>;
    case 'leaves': return <svg width={size} height={size} viewBox="0 0 24 24"><path d="M2 22 Q2 4 22 2 Q20 22 2 22Z" fill={color || '#5cc982'} /></svg>;
    case 'air': return <svg width={size * 2.6} height={size * 1.3} viewBox="0 0 48 24" style={{filter: 'drop-shadow(0 0 6px rgba(190,235,255,0.8))'}}>
                                    <path d="M2 8 H28 Q38 8 38 2 Q38 -2 34 -1 M2 16 H40 Q47 16 46 22 Q45 25 41 23"
                                    stroke={color || '#e6f7ff'} strokeWidth={5} fill="none" strokeLinecap="round" /></svg>;
    case 'waves': return <div style={{width: size * (1 + age * 0.15), height: size * (1 + age * 0.15), borderRadius: '50%',
                                      border: `4px solid ${color || '#7ff3ff'}`, opacity: 0.8}} />;
    case 'light': return <div style={{width: size * 0.5, height: size * 0.5, borderRadius: '50%', background: color || '#fff6c8',
                                      boxShadow: `0 0 ${size}px ${size * 0.3}px ${color || '#fff6c8'}`}} />;
    case 'heat': return <svg width={size} height={size * 1.4} viewBox="0 0 20 28"><path d="M6 26 Q2 20 6 14 Q10 8 6 2 M14 26 Q10 20 14 14 Q18 8 14 2"
                                     stroke={color || '#ff7a4a'} strokeWidth={3} fill="none" strokeLinecap="round" /></svg>;
    case 'gas': return <div style={{width: size * (1.2 + age * 0.05), height: size * (1.2 + age * 0.05), borderRadius: '50%',
                                    background: color || '#b8f34a', opacity: 0.45, filter: 'blur(4px)'}} />;
    default: return stuff.startsWith('obj:') ? <Thing icon={stuff} color={color || '#5aa9ff'} size={size * 1.5} f={age * 3} />
                                             : <Icon name={stuff} size={size} color={color || '#ffffff'} stroke={2.4} />;
  }
};

const Particle: React.FC<{x: number; y: number; stuff: string; color?: string; size: number; seed: number; age: number; opacity: number; rot?: number}> =
  ({x, y, stuff, color, size, seed, age, opacity, rot = 0}) => (
    <div style={{position: 'absolute', left: x, top: y, transform: `translate(-50%, -50%) rotate(${rot}deg)`, opacity, pointerEvents: 'none'}}>
      <Glyph stuff={stuff} color={color} size={size} seed={seed} age={age} />
    </div>
  );

// Where a flow leaves or enters a thing: its edge, on the side facing the other end.
const edge = (b: Box, toward: {x: number; y: number}) => {
  const c = middle(b);
  const d = Math.max(1, Math.hypot(toward.x - c.x, toward.y - c.y));
  const r = Math.min(b.w, b.h - 70) * 0.42;
  return {x: c.x + ((toward.x - c.x) / d) * r, y: c.y + ((toward.y - c.y) / d) * r};
};

// Something flowing (render/src/reel/flow.tsx): a few items, the way its stuff moves, from a to b.
const MotionFlow: React.FC<{m: Motion; a: {x: number; y: number}; b: {x: number; y: number}; local: number; frames: number; seed: string;
                            guide?: boolean; converge?: boolean; pour?: boolean; from?: number; to?: number}> =
  ({m, a, b, local, frames, seed, guide, converge, pour, from = 0, to = 1}) => {
  const {start, end} = windowOf(m, frames);
  const stuff = m.stuff || (pour ? 'drops' : 'sparks');
  return <Flow a={a} b={b} stuff={stuff} kind={kindOf(stuff, pour)} color={m.color} local={local}
               start={start + (end - start) * from} end={start + (end - start) * to} guide={guide} converge={converge}
               seed={seedOf(`${seed}|${m.type}|${m.id}|${m.to || m.into || m.dir || m.side || ''}|${stuff}|${m.at}`)}
               item={(k, size, age) => <Glyph stuff={stuff} color={m.color} size={size * 0.85} seed={k} age={age} />} />;
};

// A small jug a character pours from (a character never tips over like a jug itself).
const Jug: React.FC<{at: {x: number; y: number}; dir: number; deg: number; liquid: string}> = ({at, dir, deg, liquid}) => (
  <svg style={{position: 'absolute', left: at.x - 80, top: at.y - 80, overflow: 'visible', pointerEvents: 'none',
               filter: 'drop-shadow(0 8px 10px rgba(0,0,0,0.45))'}} width={160} height={160}>
    <g transform={`translate(80 80) rotate(${deg}) scale(${dir} 1)`}>
      <path d="M-34 -16 C-66 -16 -66 24 -34 24" stroke="#b9c4d2" strokeWidth={11} fill="none" strokeLinecap="round" />
      <path d="M-30 -36 L28 -36 L48 -48 L38 -26 L38 28 Q38 42 24 42 L-24 42 Q-38 42 -38 28 L-34 -30 Z" fill="#eef2f7"
            stroke="#7d8a9c" strokeWidth={4} strokeLinejoin="round" />
      <path d="M-36 2 L38 2 L38 28 Q38 42 24 42 L-24 42 Q-38 42 -38 28 Z" fill={liquid} opacity={0.9} />
      <path d="M-24 -26 L-26 30" stroke="#ffffff" strokeWidth={6} strokeOpacity={0.7} strokeLinecap="round" />
    </g>
  </svg>
);

// A burst outward and upward from a point.
const Spray: React.FC<{at: {x: number; y: number}; m: Motion; local: number; frames: number}> = ({at, m, local, frames}) => {
  const p = progress(m, local, frames);
  if (p <= 0 || p >= 1) return null;
  const seed = hash(m.id + m.type);
  const n = 7 + (seed % 5);                                  // a few, not a fountain
  return <>{Array.from({length: n}).map((_, i) => {
    const born = (i / n) * 0.6;
    const age = (p - born) / 0.4;
    if (age <= 0 || age >= 1) return null;
    const ang = -Math.PI / 2 + (((seed >> (i % 16)) % 100) / 100 - 0.5) * 2.4;
    const speed = 160 + ((seed * (i + 3)) % 140);
    const fall = m.stuff === 'smoke' || m.stuff === 'bubbles' || m.stuff === 'hearts' || m.stuff === 'notes' ? -60 : 260;
    const x = at.x + Math.cos(ang) * speed * age, y = at.y + Math.sin(ang) * speed * age + fall * age * age;
    return <Particle key={i} x={x} y={y} stuff={m.stuff || 'sparks'} color={m.color} size={30 + (seed >> i) % 12} seed={i} age={age * 20}
                     opacity={1 - age} rot={age * ((seed >> (i + 3)) % 2 ? 200 : -160) + i * 30} />;
  })}</>;
};

const Rain: React.FC<{b: Box; m: Motion; local: number; frames: number}> = ({b, m, local, frames}) => {
  const p = progress(m, local, frames);
  if (p <= 0 || p >= 1) return null;
  const w = Math.max(b.w, 300);
  return <>{Array.from({length: 12}).map((_, i) => {
    const q = (local / 26 + i / 12) % 1;
    return <Particle key={i} x={b.x - w / 2 + ((i * 97) % 100) / 100 * w} y={b.y - b.h / 2 - 380 + q * (b.h * 0.5 + 380)} stuff={m.stuff || 'drops'}
                     color={m.color} size={36} seed={i} age={q * 10} opacity={Math.min(1, (1 - p) * 6, p * 6)} rot={i * 23 + local * 4} />;
  })}</>;
};

const ImpactStars: React.FC<{at: {x: number; y: number}; age: number}> = ({at, age}) => (
  age < 0 || age > 18 ? null : <>{[0, 1, 2, 3, 4].map((i) => {
    const a = (i / 5) * Math.PI * 2 + age / 6;
    const r = 50 + age * 6;
    return <Particle key={i} x={at.x + Math.cos(a) * r} y={at.y + Math.sin(a) * r * 0.6} stuff="stars" size={34 - age} seed={i} age={age} opacity={1 - age / 18} rot={age * 20} />;
  })}</>
);

// A readable visual metaphor for influence: one pulse becomes a few expanding rings instead of a static glow.
const Ripple: React.FC<{at: {x: number; y: number}; m: Motion; local: number; frames: number}> = ({at, m, local, frames}) => {
  const p = progress(m, local, frames);
  if (p <= 0 || p >= 1) return null;
  const color = m.color || '#00e5ff';
  return <>{[0, 1, 2].map((i) => {
    const q = Math.max(0, Math.min(1, p * 1.35 - i * 0.22));
    const r = 35 + q * 260;
    return <div key={i} style={{position: 'absolute', left: at.x - r, top: at.y - r * 0.46, width: r * 2, height: r * 0.92,
      border: `${Math.max(2, 10 - q * 6)}px solid ${color}`, borderRadius: '50%', opacity: (1 - q) * 0.75,
      boxShadow: `0 0 22px ${color}88`, transform: `scale(${0.7 + q * 0.3})`}} />;
  })}</>;
};

const Poof: React.FC<{at: {x: number; y: number}; age: number}> = ({at, age}) => (
  age < 0 || age > 20 ? null : <>{Array.from({length: 9}).map((_, i) => {
    const a = (i / 9) * Math.PI * 2;
    const r = 30 + age * 7;
    return <Particle key={i} x={at.x + Math.cos(a) * r} y={at.y + Math.sin(a) * r} stuff="smoke" size={60 + age * 3} seed={i} age={age} opacity={1 - age / 20} />;
  })}</>
);

// Pieces of a broken thing, flying apart and falling.
const Shards: React.FC<{b: Box; m: Motion; local: number; frames: number}> = ({b, m, local, frames}) => {
  const p = progress(m, local, frames);
  if (p < 0.25) return null;
  const age = (p - 0.25) / 0.75;
  const d = Math.min(b.w, b.h - 70) * 0.82;
  const c = middle(b);
  const cuts = ['polygon(0 0, 55% 0, 40% 45%, 0 60%)', 'polygon(55% 0, 100% 0, 100% 50%, 40% 45%)',
                'polygon(0 60%, 40% 45%, 50% 100%, 0 100%)', 'polygon(40% 45%, 100% 50%, 100% 100%, 50% 100%)'];
  const dirs = [[-1, -1], [1, -1], [-1, 0.4], [1, 0.4]];
  return <>{cuts.map((clip, i) => (
    <div key={i} style={{position: 'absolute', left: c.x - d / 2 + dirs[i][0] * age * 160, top: c.y - d / 2 + dirs[i][1] * age * 120 + age * age * 380,
                         width: d, height: d, clipPath: clip, opacity: 1 - Math.max(0, age - 0.6) / 0.4,
                         transform: `rotate(${dirs[i][0] * age * 70}deg)`}}>
      <Thing icon={b.icon} color={b.color} size={d} f={local} />
    </div>))}
    {age < 0.3 ? <Particle x={c.x} y={c.y} stuff="sparks" size={60} seed={1} age={0} opacity={1 - age / 0.3} /> : null}</>;
};

type FrameBounds = {x: number; y: number; w: number; h: number};
const Bubble: React.FC<{b: Box; m: Motion; local: number; frames: number; t: Theme; frameBounds?: FrameBounds}> = ({b, m, local, frames, t, frameBounds}) => {
  const p = progress(m, local, frames);
  if (p <= 0 || p >= 1 || !m.text) return null;
  const pop = Math.min(1, p * 8) * (p > 0.9 ? (1 - p) * 10 : 1);
  const tp = top(b);
  // Match the actual 52px display font closely enough for the clamp to leave
  // the whole bubble on-screen.  The old 30px estimate under-measured long
  // repeated-word bubbles, especially in a close shot.
  const bubbleW = Math.max(180, (m.text || '').length * 34 + 60);
  const bubbleH = 112;
  const rawLeft = tp.x + 30 - bubbleW * 0.2;
  const rawTop = tp.y - 150;
  const left = frameBounds ? Math.max(frameBounds.x + 18, Math.min(rawLeft, frameBounds.x + frameBounds.w - bubbleW - 18)) : rawLeft;
  const topY = frameBounds ? Math.max(frameBounds.y + 18, Math.min(rawTop, frameBounds.y + frameBounds.h - bubbleH - 18)) : rawTop;
  return (
    <div style={{position: 'absolute', left: left + bubbleW * 0.2, top: topY, transform: `translate(-20%, 0) scale(${pop})`, transformOrigin: '10% 100%',
                 background: '#ffffff', color: '#141a2a', borderRadius: 34, padding: '18px 30px', fontFamily: t.display, fontSize: 52,
                 fontWeight: 700, whiteSpace: 'nowrap', boxShadow: '0 14px 30px rgba(0,0,0,0.4)'}}>
      {m.text}
      <div style={{position: 'absolute', left: 30, bottom: -26, width: 0, height: 0, borderLeft: '18px solid transparent',
                   borderRight: '18px solid transparent', borderTop: '30px solid #ffffff'}} />
    </div>
  );
};

// A force acting on a thing (owner, 2026-12-08: "a directional arrow where motion is depicted"): a bold arrow out of
// the thing in the force's direction, with its name on it, growing in, pulsing while it acts, then fading.
const ForceArrow: React.FC<{b: Box; m: Motion; local: number; frames: number}> = ({b, m, local, frames}) => {
  const {start, end} = windowOf(m, frames);
  if (local < start || local > end + 12) return null;
  const [ux, uy] = unit(m.dir);
  const c = middle(b);
  const r = Math.min(b.w, b.h - 70) * 0.42 + 24;
  const grow = EASES.decelerate(Math.min(1, (local - start) / 12));
  const fade = local > end ? 1 - (local - end) / 12 : 1;
  const len = 160 * grow * (1 + 0.05 * Math.sin(local / 3));
  // Never below the thing: that's where its name tag and the captions are. A downward force presses onto it from
  // above (its head touching the thing); the others start at its side and point away.
  const down = uy > 0;
  const x0 = down ? c.x : c.x + ux * r, y0 = down ? c.y - r - 30 - len : c.y + uy * r;
  const x1 = x0 + ux * len, y1 = y0 + uy * len;
  const color = m.color || '#ff9f43';
  const head = 26, px = -uy, py = ux;                       // the arrowhead's half-width runs across the arrow
  const box = 360;
  const sx = (x: number) => x - c.x + box, sy = (y: number) => y - c.y + box;
  const tip = [x1 + ux * 10, y1 + uy * 10], back = [x1 - ux * head, y1 - uy * head];
  const label = (m.label || '').toUpperCase();
  return (
    <div style={{position: 'absolute', left: c.x - box, top: c.y - box, width: box * 2, height: box * 2, opacity: fade, pointerEvents: 'none'}}>
      <svg width={box * 2} height={box * 2} style={{position: 'absolute', overflow: 'visible'}}>
        <line x1={sx(x0)} y1={sy(y0)} x2={sx(back[0])} y2={sy(back[1])} stroke="#05070d" strokeWidth={20} strokeLinecap="round" />
        <line x1={sx(x0)} y1={sy(y0)} x2={sx(back[0])} y2={sy(back[1])} stroke={color} strokeWidth={12} strokeLinecap="round" />
        <polygon points={`${sx(tip[0])},${sy(tip[1])} ${sx(back[0] + px * head)},${sy(back[1] + py * head)} ${sx(back[0] - px * head)},${sy(back[1] - py * head)}`}
                 fill={color} stroke="#05070d" strokeWidth={4} strokeLinejoin="round" />
      </svg>
      {label && grow > 0.6 ? (
        <div style={{position: 'absolute', left: sx((x0 + x1) / 2) + px * 34, top: sy((y0 + y1) / 2) + py * 34, transform: 'translate(-50%, -50%)',
                     background: 'rgba(5,7,13,0.72)', color, fontWeight: 900, fontSize: 19, letterSpacing: 1, padding: '2px 8px',
                     borderRadius: 8, whiteSpace: 'nowrap'}}>{label}</div>
      ) : null}
    </div>
  );
};

// Light rays from something opening (things without a drawn lid).
const Rays: React.FC<{b: Box; m: Motion; local: number; frames: number}> = ({b, m, local, frames}) => {
  const p = progress(m, local, frames);
  if (p <= 0.2 || p >= 1) return null;
  const c = top(b);
  const k = Math.sin(Math.PI * (p - 0.2) / 0.8);
  return <div style={{position: 'absolute', left: c.x - 200, top: c.y - 260, width: 400, height: 300, opacity: k * 0.8,
                      background: 'conic-gradient(from 150deg at 50% 100%, transparent 0deg, #fff3b0aa 10deg, transparent 20deg, #fff3b0aa 30deg, transparent 40deg, #fff3b0aa 50deg, transparent 60deg)',
                      filter: 'blur(2px)'}} />;
};

export const MotionLayer: React.FC<{motions: Motion[]; live: Record<string, Box>; local: number; frames: number; t: Theme; seed?: string; frameBounds?: FrameBounds}> =
  ({motions, live, local, frames, t, seed = '', frameBounds}) => (
  <>{motions.map((m, i) => {
    const b = live[m.id];
    if (!b) return null;
    const {start, end} = windowOf(m, frames);
    switch (m.type) {
      case 'pour': {
        const target = m.into ? live[m.into] : null;
        if (b.kind === 'character') {                      // a jug in the hand, tipping towards the target
          const dir = target ? Math.sign(target.x - b.x) || 1 : 1;
          const body = b.h - 70;
          const hand = {x: b.x + dir * body * 0.26, y: b.y - b.h / 2 + body * 0.5};
          const p = progress(m, local, frames);
          if (!started(m, local, frames) || p >= 1) return null;
          const tip = p < 0.2 ? ease(p / 0.2) : p > 0.9 ? 1 - ease((p - 0.9) / 0.1) : 1;
          const deg = dir * 68 * tip, r = (deg * Math.PI) / 180;
          const sx = dir * 46, sy = -46;                   // the spout, before tipping
          const spoutAt = {x: hand.x + sx * Math.cos(r) - sy * Math.sin(r), y: hand.y + sx * Math.sin(r) + sy * Math.cos(r)};
          const to = target ? top(target) : {x: spoutAt.x + dir * 120, y: spoutAt.y + 260};
          return <React.Fragment key={i}>
            <Jug at={hand} dir={dir} deg={deg} liquid={m.color || '#5aa9ff'} />
            <MotionFlow m={m} a={spoutAt} b={{x: to.x, y: to.y + 30}} local={local} frames={frames} seed={seed} pour from={0.2} to={0.92} />
          </React.Fragment>;
        }
        const spout = top(b);
        const dir = target ? Math.sign(target.x - b.x) || 1 : 1;
        const from = {x: spout.x + dir * Math.min(b.w, b.h) * 0.3, y: spout.y + 30};
        const to = target ? top(target) : {x: from.x + dir * 120, y: from.y + 260};
        return <MotionFlow key={i} m={m} a={from} b={{x: to.x, y: to.y + 30}} local={local} frames={frames} seed={seed} pour from={0.2} to={0.92} />;
      }
      case 'emit': {
        const target = m.to ? live[m.to] : null;
        if (target) return <MotionFlow key={i} m={m} a={edge(b, middle(target))} b={edge(target, middle(b))} local={local} frames={frames} seed={seed} />;
        if (m.dir) {                                       // a jet out of one side (thrust out of an engine's back)
          const [ux, uy] = unit(m.dir);
          const c = middle(b);
          const r = Math.min(b.w, b.h) * 0.42;
          const a = {x: c.x + ux * r, y: c.y + uy * r};
          return <MotionFlow key={i} m={m} a={a} b={{x: a.x + ux * 300, y: a.y + uy * 300}} local={local} frames={frames} seed={seed} guide={false} />;
        }
        return <Spray key={i} at={top(b)} m={m} local={local} frames={frames} />;
      }
      case 'rain': return <Rain key={i} b={b} m={m} local={local} frames={frames} />;
      case 'absorb': {                                     // streams into the thing from one side (an intake)
        const [ux, uy] = m.side === 'right' ? [1, 0] : m.side === 'top' ? [0, -1] : m.side === 'bottom' ? [0, 1] : [-1, 0];
        const c = middle(b);
        const r = Math.min(b.w, b.h) * 0.38;
        const mouth = {x: c.x + ux * r, y: c.y + uy * r};
        return <MotionFlow key={i} m={m} a={{x: mouth.x + ux * 380, y: mouth.y + uy * 380}} b={mouth} local={local} frames={frames}
                           seed={seed} guide={false} converge />;
      }
      case 'hit': return <ImpactStars key={i} at={middle(b)} age={local - (start + (end - start) * 0.45)} />;
      case 'throw': {
        const target = m.to ? live[m.to] : null;
        const from = m.by && live[m.by] ? handPoint(live[m.by]) : middle(b);
        return target ? <React.Fragment key={i}><MotionFlow m={{...m, stuff: m.stuff || 'sparks'}} a={from} b={middle(target)} local={local} frames={frames} seed={seed} /><ImpactStars at={middle(target)} age={local - (start + (end - start) * 0.78)} /></React.Fragment> : null;
      }
      case 'talk': {
        const text = m.text || '...';
        const target = m.to ? live[m.to] : null;
        return <React.Fragment key={i}>
          <Bubble b={b} m={{...m, type: 'bubble', text}} local={local} frames={frames} t={t} frameBounds={frameBounds} />
          {target ? <MotionFlow m={{...m, stuff: 'waves'}} a={edge(b, middle(target))} b={edge(target, middle(b))}
                         local={local} frames={frames} seed={seed} /> : null}
        </React.Fragment>;
      }
      case 'think': {
        const text = m.text || m.stuff?.replace('obj:', '') || '?';
        return <Bubble key={i} b={b} m={{...m, type: 'bubble', text}} local={local} frames={frames} t={t} frameBounds={frameBounds} />;
      }
      case 'merge': return <Poof key={i} at={middle(b)} age={local - (start + (end - start) * 0.45)} />;
      case 'split': case 'explode': return <Shards key={i} b={b} m={{...m, type: 'break'}} local={local} frames={frames} />;
      case 'scramble': return <Bubble key={i} b={b} m={{...m, type: 'bubble', text: m.text || 'A B → ⟟ ⌁'}} local={local} frames={frames} t={t} />;
      case 'collide': {
        const other = m.with ? live[m.with] : null;
        const at = other ? {x: (middle(b).x + middle(other).x) / 2, y: (middle(b).y + middle(other).y) / 2} : middle(b);
        return <ImpactStars key={i} at={at} age={local - (start + (end - start) * 0.72)} />;
      }
      case 'ripple': return <Ripple key={i} at={middle(b)} m={m} local={local} frames={frames} />;
      case 'force': return <ForceArrow key={i} b={b} m={m} local={local} frames={frames} />;
      case 'transform': return <Poof key={i} at={middle(b)} age={local - (start + (end - start) * 0.3)} />;
      case 'break': return <Shards key={i} b={b} m={m} local={local} frames={frames} />;
      case 'bubble': return <Bubble key={i} b={b} m={m} local={local} frames={frames} t={t} frameBounds={frameBounds} />;
      case 'open': return b.icon.startsWith('obj:') ? null : <Rays key={i} b={b} m={m} local={local} frames={frames} />;
      case 'fly': {
        const p = progress(m, local, frames);
        if (p <= 0 || p >= 1) return null;
        const [ux, uy] = m.dir === 'left' ? [-1, 0] : m.dir === 'up' ? [0, -1] : m.dir === 'down' ? [0, 1] : [1, 0];
        const c = middle(b);
        return <React.Fragment key={i}>{Array.from({length: 7}).map((_, k) => {
          const q = (local / 10 + k / 7) % 1;
          const off = (k - 3) * 34;
          const x = c.x - ux * (120 + q * 380) + uy * off, y = c.y - uy * (120 + q * 380) + ux * off;
          return <div key={k} style={{position: 'absolute', left: x, top: y, width: ux ? 110 : 6, height: ux ? 6 : 110, borderRadius: 3,
                                      background: '#ffffff', opacity: 0.5 * (1 - q), transform: 'translate(-50%, -50%)'}} />;
        })}{m.stuff ? <MotionFlow m={m} a={c} b={{x: c.x - ux * 320, y: c.y - uy * 320}} local={local} frames={frames} seed={seed} guide={false} /> : null}
        </React.Fragment>;
      }
      case 'launch': {
        const p = progress(m, local, frames);
        if (p <= 0 || p >= 1) return null;
        const k = p < 0.15 ? 0 : Math.pow((p - 0.15) / 0.85, 2);
        const base = {x: b.x, y: b.y + b.h * 0.3 - 1500 * k};
        return <React.Fragment key={i}>{Array.from({length: 12}).map((_, j) => {
          const q = (local / 6 + j / 12) % 1;
          return <Particle key={j} x={base.x + Math.sin(j * 2.3) * 22 * q} y={base.y + q * 260} stuff={m.stuff || 'fire'} color={m.color}
                           size={46 - q * 20} seed={j} age={q * 20} opacity={(1 - q) * Math.min(1, p * 8)} />;
        })}{p < 0.3 ? <Particle x={b.x} y={b.y + b.h * 0.4} stuff="smoke" size={160} seed={1} age={p * 30} opacity={1 - p / 0.3} /> : null}
        </React.Fragment>;
      }
      case 'scan': {
        const p = progress(m, local, frames);
        if (p <= 0 || p >= 1) return null;
        const y = b.y - b.h / 2 + b.h * p;
        const c = m.color || '#2ee6a6';
        return <React.Fragment key={i}>
          <div style={{position: 'absolute', left: b.x - b.w * 0.6, top: y - 4, width: b.w * 1.2, height: 8, borderRadius: 4,
                       background: c, boxShadow: `0 0 30px 8px ${c}`, opacity: 0.9}} />
          <div style={{position: 'absolute', left: b.x - b.w * 0.6, top: b.y - b.h / 2, width: b.w * 1.2, height: y - (b.y - b.h / 2),
                       background: `linear-gradient(180deg, transparent, ${c}33)`}} />
        </React.Fragment>;
      }
      case 'orbit': {
        const c = m.around ? live[m.around] : null;
        const p = progress(m, local, frames);
        if (!c || p <= 0 || p >= 1) return null;
        const mid = middle(c);
        const rx = Math.max(c.w * 0.75, 240), ry = rx * 0.32;
        return <svg key={i} style={{position: 'absolute', left: mid.x - rx - 10, top: mid.y - ry - 10, overflow: 'visible'}}
                    width={rx * 2 + 20} height={ry * 2 + 20}>
          <ellipse cx={rx + 10} cy={ry + 10} rx={rx} ry={ry} fill="none" stroke="#ffffff" strokeOpacity={0.25 * Math.min(1, p * 6)}
                   strokeWidth={4} strokeDasharray="12 14" />
        </svg>;
      }
      case 'run': case 'walk': {
        const p = progress(m, local, frames);
        return p > 0 && p < 1 ? <Spray key={i} at={{x: b.x, y: b.y + b.h / 2 - 20}} m={{...m, stuff: 'dust'}} local={local} frames={frames} /> : null;
      }
      default: return null;
    }
  })}</>
);
