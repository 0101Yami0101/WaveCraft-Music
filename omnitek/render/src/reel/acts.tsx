import React from 'react';
import {interpolate} from 'remotion';
import {Theme} from '../theme';
import {Thing} from './heroes';
import {WordTile} from './machines';
import {FX_AT} from './fx';

// Things happening BETWEEN actors (video/stage.py "send" and "check"): something is dragged out of
// one thing and hauled to another, a stream of items pours across, something is thrown into a bin,
// a red pen ticks words off one by one. Plus the automatic acting that goes with them: whoever is
// pulling strains, whoever checks holds a magnifier and looks smug, everyone looks at the action.
// Timings must match voice/sfx.py (send_timing, CHECK_START/CHECK_STEP), where the sounds are.

const clamp = {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'} as const;
const lerp = (a: number, b: number, t: number) => a + (b - a) * t;
const ease = (t: number) => (t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2);
const backOut = (t: number) => 1 + 2.2 * Math.pow(t - 1, 3) + 1.2 * Math.pow(t - 1, 2);

export const CHECK_START = 14, CHECK_STEP = 12;
export const INK = '#e8283c';

export const sendTiming = (style: string, frames: number) => {
  if (style === 'haul') {
    const start = FX_AT + 16;
    return {start, arrive: start + Math.max(30, Math.min(75, Math.round(frames * 0.45)))};
  }
  if (style === 'throw') return {start: FX_AT + 8, arrive: FX_AT + 34};
  if (style === 'stream') return {start: FX_AT, arrive: FX_AT + 30};
  return {start: FX_AT + 4, arrive: FX_AT + 20};
};

type Box = {x: number; y: number; w: number; h: number; kind: string; color: string};

// Where things leave or arrive: a character's front hand (on the side facing the other end; the robot's
// "pull" grip at robot units (372, 318) in a 620-tall box drawn (h - 70) tall from the actor's top), else the middle.
const port = (a: Box, toward: Box) => {
  if (a.kind !== 'character') return {x: a.x, y: a.y - a.h * 0.06};
  const body = a.h - 70;
  return {x: a.x + Math.sign(toward.x - a.x || 1) * body * ((372 - 180) / 620), y: a.y - a.h / 2 + body * ((318 + 40) / 620)};
};

// ---------------------------------------------------------------- automatic acting
export type Acting = {pose?: string; mood?: string; prop?: string; lookAt?: string; jitter?: number; recoil?: number};

export const actingFor = (state: any, id: string, local: number, frames: number): Acting => {
  const out: Acting = {};
  const me = state.actors?.[id];
  for (const act of state.acts || []) {
    if (act.type === 'send') {
      const {start, arrive} = sendTiming(act.style, frames);
      if (me?.kind === 'character' && act.to === id && act.style === 'haul') {
        Object.assign(out, {pose: 'pull', lookAt: act.from, mood: local < arrive ? 'strained' : 'proud'});
      } else if (me?.kind === 'character' && (act.by === id || act.from === id)) {
        Object.assign(out, {pose: act.style === 'throw' ? 'throw' : 'point', lookAt: act.to});
      } else if (act.to === id) {
        out.lookAt = out.lookAt || act.from;
      }
      if (act.from === id && act.style === 'haul' && local >= FX_AT && local < start + 6) out.jitter = 1;   // being emptied
      if (act.to === id && local >= arrive) out.recoil = local - arrive;                                     // hit by it
    } else if (act.type === 'check' && act.by === id) {
      Object.assign(out, {pose: 'point', prop: me?.prop || 'magnifier', lookAt: act.id,
                          mood: !me?.mood || me.mood === 'calm' ? 'smug' : me.mood});
    }
  }
  return out;
};

// What a character looks at when nothing involves it: the highlighted thing, else whatever just
// appeared, else its nearest neighbour.
export const lookTarget = (state: any, before: any, id: string, acting: Acting): string | null => {
  const actors = state.actors || {};
  if (acting.lookAt && actors[acting.lookAt]) return acting.lookAt;
  const others = Object.keys(actors).filter((k) => k !== id && !actors[k].cut);
  const lit = others.find((k) => actors[k].hl) || (state.fx || []).map((f: any) => f.id).find((k: string) => k !== id && actors[k]);
  if (lit) return lit;
  const fresh = others.filter((k) => !before?.actors?.[k]);
  if (fresh.length) return fresh[fresh.length - 1];
  const me = actors[id];
  if (!me || !others.length) return null;
  return others.reduce((best, k) => (Math.abs(actors[k].x - me.x) < Math.abs(actors[best].x - me.x) ? k : best), others[0]);
};

// ---------------------------------------------------------------- the travelling things
const Puff: React.FC<{x: number; y: number; age: number}> = ({x, y, age}) => (
  <div style={{position: 'absolute', left: x - 20 - age * 1.5, top: y - 20 - age * 1.5, width: 40 + age * 3, height: 40 + age * 3, borderRadius: '50%',
               background: 'rgba(200,210,230,0.55)', opacity: Math.max(0, 0.6 - age / 22), filter: 'blur(2px)'}} />
);

const Haul: React.FC<{act: any; A: Box; B: Box; local: number; frames: number; t: Theme}> = ({act, A, B, local, frames, t}) => {
  const {start, arrive} = sendTiming('haul', frames);
  const e = local - FX_AT;
  if (e < 0) return null;
  const size = Math.max(220, Math.min(300, A.w * 0.9));              // big: it's the WHOLE model being dragged
  const from = {x: A.x, y: A.y - A.h * 0.05};
  const out = {x: A.x + Math.sign(B.x - A.x) * 30, y: A.y - A.h / 2 - size * 0.55};
  const to = port(B, A);
  const p = interpolate(e, [0, 16], [0, 1], clamp);
  const q = interpolate(local, [start, arrive], [0, 1], clamp);
  const r = interpolate(local, [arrive, arrive + 8], [0, 1], clamp);
  if (r >= 1) return <ArrivalRing x={to.x} y={to.y} age={local - arrive} color={t.accent} />;
  const eq = ease(q);
  const x = q > 0 ? lerp(out.x, to.x, eq) : lerp(from.x, out.x, p);
  const y = (q > 0 ? lerp(out.y, to.y, eq) - Math.sin(Math.PI * eq) * 40 : lerp(from.y, out.y, backOut(p))) + Math.sin(local / 3) * 8 * (1 - q);
  const stretch = Math.sin(Math.PI * p) * (q > 0 ? 0 : 1);           // squeezes out like toothpaste
  const sx = (0.35 + 0.65 * p) * (1 - 0.25 * stretch) * (1 - r * 0.8), sy = (0.35 + 0.65 * p) * (1 + 0.35 * stretch) * (1 - r * 0.8);
  const rot = Math.sin(local / 4) * 9 * (q > 0 && q < 1 ? 1 : 0.3);
  const sag = 70 * (1 - q) + 20;
  const mx = (x + to.x) / 2, my = (y + to.y) / 2 + sag;
  return (
    <>
      {/* sparks while it is wrenched out */}
      {p < 1 ? Array.from({length: 8}).map((_, i) => {
        const a = -Math.PI / 2 + (i - 3.5) * 0.32;
        const d = 40 + e * 9;
        return <div key={`s${i}`} style={{position: 'absolute', left: from.x + Math.cos(a) * d, top: A.y - A.h / 2 + Math.sin(a) * d, width: 18, height: 5,
                                          borderRadius: 3, background: t.gold, opacity: 1 - p, transform: `rotate(${(a * 180) / Math.PI}deg)`}} />;
      }) : null}
      {/* dust kicked up along the way */}
      {q > 0 && q < 1 ? [1, 2, 3, 4, 5].map((k) => {
        const qq = Math.max(0, q - k * 0.07);
        return <Puff key={`p${k}`} x={lerp(out.x, to.x, ease(qq))} y={lerp(out.y, to.y, ease(qq)) + size * 0.3} age={k * 4} />;
      }) : null}
      {/* the rope it's dragged by */}
      {q > 0 ? (
        <svg style={{position: 'absolute', left: 0, top: 0, overflow: 'visible'}} width={1} height={1}>
          <path d={`M${to.x} ${to.y} Q${mx} ${my} ${x} ${y}`} stroke="#6b4a26" strokeWidth={14} fill="none" strokeLinecap="round" />
          <path d={`M${to.x} ${to.y} Q${mx} ${my} ${x} ${y}`} stroke="#c8a46a" strokeWidth={8} fill="none" strokeLinecap="round" strokeDasharray="14 10" />
        </svg>
      ) : null}
      <div style={{position: 'absolute', left: x - size / 2, top: y - size / 2, width: size, height: size,
                   transform: `rotate(${rot}deg) scale(${sx}, ${sy})`, filter: `drop-shadow(0 18px 24px rgba(0,0,0,0.5)) drop-shadow(0 0 30px ${A.color}55)`}}>
        <Thing icon={act.icon} color={A.color} size={size} f={local} />
      </div>
      {act.label && q < 1 ? <TravelLabel x={x} y={y + size * 0.62} text={act.label} t={t} /> : null}
    </>
  );
};

const TravelLabel: React.FC<{x: number; y: number; text: string; t: Theme}> = ({x, y, text, t}) => (
  <div style={{position: 'absolute', left: x, top: y, transform: 'translateX(-50%)', fontFamily: t.font, fontSize: 34, fontWeight: 900,
               letterSpacing: 2, textTransform: 'uppercase', color: t.text, whiteSpace: 'nowrap', textShadow: '0 3px 10px rgba(0,0,0,0.7)'}}>{text}</div>
);

const ArrivalRing: React.FC<{x: number; y: number; age: number; color: string}> = ({x, y, age, color}) => {
  if (age > 22) return null;
  const r = 30 + age * 9;
  return <div style={{position: 'absolute', left: x - r, top: y - r, width: 2 * r, height: 2 * r, borderRadius: '50%',
                      border: `${Math.max(1, 10 - age / 2)}px solid ${color}`, opacity: Math.max(0, 1 - age / 22)}} />;
};

const Stream: React.FC<{act: any; A: Box; B: Box; local: number; frames: number; t: Theme}> = ({act, A, B, local, frames, t}) => {
  const words: string[] = act.words?.length ? act.words : [];      // no words given: the thing itself streams across
  const a = port(A, B), b = port(B, A);
  const every = 6, travel = 30;
  const count = Math.max(1, Math.floor((frames - FX_AT - travel - 6) / every));
  const items: React.ReactNode[] = [];
  for (let k = 0; k < count; k++) {
    const q = (local - FX_AT - k * every) / travel;
    if (q <= 0 || q >= 1) continue;
    const lane = ((k * 37) % 5 - 2) * 40;                              // spread out, so it reads as a flood
    const x = lerp(a.x, b.x, q), y = lerp(a.y, b.y, q) - Math.sin(Math.PI * q) * (150 + lane) + lane;
    const fade = Math.min(1, q * 6, (1 - q) * 6);
    items.push(<div key={k} style={{position: 'absolute', left: x, top: y, opacity: fade,
                                    transform: `translate(-50%, -50%) rotate(${(q - 0.5) * (k % 2 ? 30 : -30)}deg) scale(${0.85 + 0.35 * Math.sin(Math.PI * q)})`}}>
      {words.length ? <WordTile word={words[k % words.length]} color={A.color} font={t.display} />
                    : <Thing icon={act.icon} color={A.color} size={74} f={local + k * 7} />}</div>);
  }
  const lastArrival = FX_AT + (count - 1) * every + travel;
  return <>{items}{local > FX_AT + travel && local < lastArrival + 4 ? <Glow x={b.x} y={b.y} color={A.color} f={local} /> : null}</>;
};

const Glow: React.FC<{x: number; y: number; color: string; f: number}> = ({x, y, color, f}) => (
  <div style={{position: 'absolute', left: x - 90, top: y - 90, width: 180, height: 180, borderRadius: '50%',
               background: `radial-gradient(circle, ${color}88, transparent 65%)`, opacity: 0.6 + 0.3 * Math.sin(f / 2)}} />
);

const Throw: React.FC<{act: any; A: Box; B: Box; local: number; frames: number; t: Theme}> = ({act, A, B, local, frames, t}) => {
  const {start, arrive} = sendTiming('throw', frames);
  const a = {x: A.x, y: A.y - A.h * 0.2}, b = {x: B.x, y: B.y - B.h * 0.25};
  if (local < FX_AT) return null;
  const q = interpolate(local, [start, arrive], [0, 1], clamp);
  if (local > arrive + 22) return null;
  if (local >= arrive) return <ArrivalRing x={b.x} y={b.y} age={local - arrive} color={t.bad} />;
  const lift = interpolate(local, [FX_AT, start], [0, 1], clamp);
  const x = lerp(a.x, b.x, q), y = lerp(a.y, b.y, q) - Math.sin(Math.PI * q) * 280 - lift * 30 * (1 - q);
  const sink = interpolate(q, [0.85, 1], [1, 0.4], clamp);
  return (
    <div style={{position: 'absolute', left: x, top: y, transform: `translate(-50%, -50%) rotate(${q * 620}deg) scale(${sink})`,
                 filter: 'drop-shadow(0 12px 18px rgba(0,0,0,0.5))'}}>
      {act.words?.length ? <WordTile word={act.words[0]} color={t.bad} font={t.display} />
                         : <Thing icon={act.icon} color={A.color} size={140} f={local} />}
    </div>
  );
};

const Fly: React.FC<{act: any; A: Box; B: Box; local: number; frames: number; t: Theme}> = ({act, A, B, local, frames, t}) => {
  const {start, arrive} = sendTiming('fly', frames);
  const a = port(A, B), b = port(B, A);
  if (local < start || local > arrive + 22) return null;
  if (local >= arrive) return <ArrivalRing x={b.x} y={b.y} age={local - arrive} color={A.color} />;
  const q = interpolate(local, [start, arrive], [0, 1], clamp);
  return (
    <>
      {[3, 2, 1, 0].map((k) => {
        const qq = Math.max(0, q - k * 0.06);
        return <div key={k} style={{position: 'absolute', left: lerp(a.x, b.x, ease(qq)), top: lerp(a.y, b.y, ease(qq)) - Math.sin(Math.PI * qq) * 60,
                                    transform: 'translate(-50%, -50%)', opacity: k ? 0.25 / k : 1}}>
          {act.words?.length ? <WordTile word={act.words[0]} color={A.color} scale={0.8} font={t.display} />
                             : <Thing icon={act.icon} color={A.color} size={120} f={local} />}
        </div>;
      })}
    </>
  );
};

export const Sends: React.FC<{state: any; live: Record<string, any>; local: number; frames: number; t: Theme}> = ({state, live, local, frames, t}) => (
  <>
    {(state.acts || []).filter((a: any) => a.type === 'send' && live[a.from] && live[a.to]).map((act: any, i: number) => {
      const P = act.style === 'haul' ? Haul : act.style === 'stream' ? Stream : act.style === 'throw' ? Throw : Fly;
      return <P key={`${act.from}-${act.to}-${i}`} act={act} A={live[act.from]} B={live[act.to]} local={local} frames={frames} t={t} />;
    })}
  </>
);
