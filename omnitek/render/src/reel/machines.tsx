import React from 'react';
import {interpolate, spring} from 'remotion';
import {Theme} from '../theme';
import {Thing} from './heroes';
import {SubLabel} from './zoom';

// Mechanisms that SHOW how something works: word tiles you can read, a race
// between speeds, a conveyor that moves things one at a time.

const clamp = {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'} as const;

export const WordTile: React.FC<{word: string; color: string; scale?: number; font?: string}> = ({word, color, scale = 1, font}) => (
  <div style={{padding: `${16 * scale}px ${30 * scale}px ${20 * scale}px`, borderRadius: 20 * scale,
               background: 'linear-gradient(180deg, #ffffff, #e9eef6)', color: '#101624', fontFamily: font,
               fontSize: 54 * scale, fontWeight: 600, letterSpacing: 0.3, boxShadow: `0 ${8 * scale}px 0 ${color}, 0 ${18 * scale}px 30px rgba(0,0,0,0.45)`,
               whiteSpace: 'nowrap', lineHeight: 1}}>{word}</div>
);

// A red pen ticking or crossing each word in turn ("check" in video/stage.py): `marks` per word,
// the first at `markAt` frames into the beat, then one every `step` frames (render/src/reel/acts.tsx).
const INK = '#e8283c';
const tileWidth = (w: string) => w.length * 29 + 60;          // WordTile at scale 1: ~29px a letter + padding

const Pen: React.FC<{x: number; y: number; wiggle: number; opacity: number}> = ({x, y, wiggle, opacity}) => (
  <svg width={60} height={170} style={{position: 'absolute', left: x - 8, top: y - 160, overflow: 'visible', opacity,
                                       transform: `rotate(${28 + wiggle * 8}deg)`, transformOrigin: '8px 160px',
                                       filter: 'drop-shadow(0 10px 14px rgba(0,0,0,0.5))'}}>
    <rect x={0} y={20} width={28} height={118} rx={10} fill={INK} stroke="#7a0f1a" strokeWidth={3} />
    <rect x={0} y={20} width={28} height={32} rx={10} fill="#2a2f3e" />
    <path d="M2 136 L14 166 L26 136 Z" fill="#f3e3c3" /><path d="M10 156 L14 166 L18 156 Z" fill={INK} />
  </svg>
);

// The mark sits on the tile's top-right corner, so the word stays readable.
const Mark: React.FC<{yes: boolean; m: number}> = ({yes, m}) => (
  <svg width={62} height={57} viewBox="0 0 120 110" style={{position: 'absolute', right: -24, top: -34, overflow: 'visible',
                                                             transform: `scale(${0.6 + 0.4 * m})`, filter: 'drop-shadow(0 3px 4px rgba(0,0,0,0.5))'}}>
    {yes ? <path d="M20 60 L48 88 L104 16" stroke={INK} strokeWidth={18} fill="none" strokeLinecap="round" strokeLinejoin="round"
                 strokeDasharray={150} strokeDashoffset={150 * (1 - m)} />
         : <path d="M22 18 L98 94 M98 18 L22 94" stroke={INK} strokeWidth={18} fill="none" strokeLinecap="round"
                 strokeDasharray={220} strokeDashoffset={220 * (1 - m)} />}
  </svg>
);

export const Words: React.FC<{words: string[]; prev?: string[]; label: string; color: string; t: Theme; local: number; fps: number; delay: number;
                              marks?: string[]; markAt?: number; step?: number}> =
  ({words, prev, label, color, t, local, fps, delay, marks, markAt = 0, step = 12}) => {
  const keep = prev ? prev.filter((w, i) => words[i] === w).length : 0;
  const widths = words.map(tileWidth);
  const centres = widths.map((w, i) => widths.slice(0, i).reduce((a, b) => a + b + 24, 0) + w / 2);
  let pen: React.ReactNode = null;
  if (marks && marks.length) {
    const n = Math.min(marks.length, words.length);
    const s = (local - markAt) / step;
    const k = Math.max(0, Math.min(n - 1, Math.floor(s)));
    const ph = s - Math.floor(s);
    const move = k < n - 1 && s >= 0 && ph > 0.6 ? (ph - 0.6) / 0.4 : 0;
    const x = centres[k] + (k < n - 1 ? (centres[k + 1] - centres[k]) * move : 0) + 18;
    const opacity = interpolate(local, [markAt - 10, markAt - 2, markAt + n * step + 4, markAt + n * step + 14], [0, 1, 1, 0], clamp);
    if (opacity > 0) pen = <Pen x={x} y={50 - (s < 0 ? 40 * (-s) : 0)} wiggle={Math.sin(local * 1.7) * (ph < 0.5 ? 1 : 0.2)} opacity={opacity} />;
  }
  return (
    <div style={{display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 22}}>
      <div style={{display: 'flex', gap: 24, position: 'relative'}}>
        {words.map((w, i) => {
          const fresh = i >= keep;
          const at = delay + (fresh ? (i - keep) * 6 : 0);
          const s = fresh ? spring({frame: local - at, fps, config: {damping: 9, stiffness: 160}}) : 1;
          const drop = fresh ? interpolate(local - at, [0, 10], [-160, 0], clamp) : 0;
          const mark = marks?.[i];
          const mAt = markAt + i * step;
          const m = mark ? interpolate(local, [mAt, mAt + 6], [0, 1], clamp) : 0;
          const shake = mark === 'no' && local >= mAt && local < mAt + 14 ? Math.sin((local - mAt) * 2.2) * 9 * (1 - (local - mAt) / 14) : 0;
          return (
            <div key={`${i}-${w}`} style={{position: 'relative',
                                          transform: `translate(${shake}px, ${drop}px) rotate(${(1 - Math.min(1, s)) * (i % 2 ? 12 : -12)}deg) scale(${Math.max(0, s)})`,
                                          filter: mark === 'no' && m >= 1 ? 'saturate(0.4) brightness(0.85)' : undefined}}>
              <WordTile word={w} color={mark ? (mark === 'yes' ? t.good : t.bad) : (i % 2 ? t.accent2 : color)} font={t.display} />
              {m > 0 ? <div style={{position: 'absolute', inset: 0, borderRadius: 20, background: mark === 'yes' ? t.good : t.bad, opacity: 0.22 * m}} /> : null}
              {mark === 'no' && m > 0 ? <div style={{position: 'absolute', left: 10, right: 10, top: '48%', height: 8, borderRadius: 4,
                                                     background: INK, transformOrigin: 'left', transform: `scaleX(${m})`}} /> : null}
              {m > 0 ? <Mark yes={mark === 'yes'} m={m} /> : null}
            </div>
          );
        })}
        {pen}
      </div>
      <SubLabel text={label} t={t} />
    </div>
  );
};

export const Race: React.FC<{lanes: any[]; label: string; t: Theme; local: number; fps: number; frame: number; w: number}> =
  ({lanes, label, t, local, fps, frame, w}) => {
  const top = Math.max(...lanes.map((l) => l.speed || 1), 1);
  const track = w - 330;
  return (
    <div style={{width: '100%'}}>
      <SubLabel text={label} t={t} style={{marginBottom: 18, marginLeft: 300}} />
      {lanes.map((l, i) => {
        const time = 50 * (top / (l.speed || 1));                  // fastest finishes in ~1.7 s
        const p = interpolate(local - 12, [0, time], [0, 1], {...clamp});
        const eased = 1 - Math.pow(1 - p, 1.6);
        const winner = (l.speed || 1) === top;
        const done = p >= 1;
        const pop = done && winner ? spring({frame: local - 12 - time, fps, config: {damping: 9}}) : 0;
        const fast = (l.speed || 1) >= top * 0.7;
        return (
          <div key={i} style={{display: 'flex', alignItems: 'center', height: 130, gap: 20}}>
            <div style={{width: 280, fontSize: 44, fontWeight: 900, textAlign: 'right', color: winner ? t.text : t.muted}}>{l.label}</div>
            <div style={{position: 'relative', width: track, height: 96, borderRadius: 48, background: 'rgba(0,0,0,0.35)',
                         border: `3px solid ${t.panel}`, overflow: 'visible'}}>
              <div style={{position: 'absolute', left: 30, right: 30, top: 46, height: 4,
                           backgroundImage: `repeating-linear-gradient(90deg, ${t.muted}66 0 26px, transparent 26px 52px)`}} />
              <div style={{position: 'absolute', right: 18, top: 8, bottom: 8, width: 16,
                           backgroundImage: 'repeating-linear-gradient(0deg, #fff 0 10px, #111 10px 20px)', borderRadius: 4}} />
              {fast && p > 0 && p < 1 ? Array.from({length: 4}).map((_, k) => (
                <div key={k} style={{position: 'absolute', left: 20 + eased * (track - 140) - 120 - k * 30, top: 22 + k * 16, width: 110 - k * 20, height: 5,
                                     borderRadius: 3, background: '#fff', opacity: 0.5 - k * 0.1}} />
              )) : null}
              <div style={{position: 'absolute', left: 10 + eased * (track - 120), top: -8,
                           transform: `translateY(${Math.sin(frame / (fast ? 2.5 : 7)) * (p > 0 && p < 1 ? 5 : 0)}px)`}}>
                <Thing icon={l.icon} color={winner ? t.good : t.warn} size={108} f={frame} />
              </div>
              {pop > 0 ? (
                <div style={{position: 'absolute', right: -130, top: -2, fontFamily: t.display, fontSize: 58, fontWeight: 700, color: t.gold,
                             transform: `scale(${pop}) rotate(-8deg)`, textShadow: '0 6px 18px rgba(0,0,0,0.5)'}}>1st!</div>
              ) : null}
            </div>
          </div>
        );
      })}
    </div>
  );
};

export const Conveyor: React.FC<{words: string[]; label: string; t: Theme; frame: number; w: number; color: string}> =
  ({words, label, t, frame, w, color}) => {
  const items = words.length ? words : ['•', '•', '•', '•'];
  const beltW = w - 40;
  const roll = frame * 4;
  return (
    <div style={{position: 'relative', width: '100%', height: '100%'}}>
      {items.map((word, i) => {
        const q = ((frame / 150) + i / items.length) % 1;
        const x = q * (beltW - 140);
        const fade = Math.min(1, q * 8, (1 - q) * 8);
        return (
          <div key={i} style={{position: 'absolute', left: 20 + x, top: 120 - Math.abs(Math.sin(q * Math.PI * 10)) * 6, opacity: fade}}>
            <WordTile word={word} color={color} scale={0.8} font={t.display} />
          </div>
        );
      })}
      <div style={{position: 'absolute', left: 0, right: 0, top: 210, height: 64, borderRadius: 32, background: '#1a2030',
                   border: `4px solid ${t.panel}`, overflow: 'hidden'}}>
        <div style={{position: 'absolute', inset: 0, backgroundImage: `repeating-linear-gradient(90deg, #2b3448 0 18px, transparent 18px 46px)`,
                     backgroundPosition: `${roll}px 0`}} />
      </div>
      {Array.from({length: 7}).map((_, i) => (
        <svg key={i} width={52} height={52} style={{position: 'absolute', left: 14 + i * ((beltW - 52) / 6), top: 216}}>
          <circle cx={26} cy={26} r={22} fill="#3a4560" stroke="#0e121c" strokeWidth={3} />
          <g transform={`rotate(${roll * 2} 26 26)`}><line x1={26} y1={6} x2={26} y2={46} stroke="#0e121c" strokeWidth={4} /><line x1={6} y1={26} x2={46} y2={26} stroke="#0e121c" strokeWidth={4} /></g>
        </svg>
      ))}
      <div style={{position: 'absolute', left: 0, right: 0, top: 300, display: 'flex', justifyContent: 'center'}}><SubLabel text={label} t={t} /></div>
    </div>
  );
};
