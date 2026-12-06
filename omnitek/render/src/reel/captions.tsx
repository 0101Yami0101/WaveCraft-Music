import React from 'react';
import {spring} from 'remotion';
import {Theme} from '../theme';

// Burned-in word captions for Shorts (most are watched muted). Timings come from the narrator: the speech
// recogniser's word times, matched to the script's own spelling (voice/qwen.py word_times), placed on the
// timeline in video/props.py. Shows a few words at a time; the word being said pops and lights up.

type Word = {w: string; s: number; e: number};
const MAX_WORDS = 3;
const BREAK_GAP = 0.35;            // a pause this long starts a new group
const HOLD = 0.45;                 // a group stays this long after its last word

const groups = (words: Word[]) => {
  const out: Word[][] = [];
  let cur: Word[] = [];
  words.forEach((w, i) => {
    const prev = words[i - 1];
    const breaks = cur.length >= MAX_WORDS || (prev && (w.s - prev.e > BREAK_GAP || /[.!?,;:]$/.test(prev.w)));
    if (cur.length && breaks) { out.push(cur); cur = []; }
    cur.push(w);
  });
  if (cur.length) out.push(cur);
  return out;
};

const tidy = (w: string) => w.replace(/^["'(]+|["'),.;:]+$/g, '');

export const WordCaptions: React.FC<{words: Word[]; frame: number; fps: number; t: Theme; top: number; size?: number}> =
  ({words, frame, fps, t, top, size = 84}) => {
  if (!words || !words.length) return null;
  const now = frame / fps;
  const all = groups(words);
  const g = all.find((grp, i) => now >= grp[0].s - 0.05 && now < Math.min(grp[grp.length - 1].e + HOLD, all[i + 1]?.[0].s ?? Infinity));
  if (!g) return null;
  const start = Math.round(g[0].s * fps);
  const pop = spring({frame: frame - start, fps, config: {damping: 12, stiffness: 180}});
  return (
    <div style={{position: 'absolute', left: 40, right: 40, top, display: 'flex', justifyContent: 'center', flexWrap: 'wrap',
                 transform: `scale(${0.85 + 0.15 * pop})`, pointerEvents: 'none'}}>
      {g.map((w, i) => {
        const on = now >= w.s && now < (g[i + 1]?.s ?? w.e + HOLD);
        const said = now >= w.s;
        const wp = spring({frame: frame - Math.round(w.s * fps), fps, config: {damping: 10, stiffness: 220}});
        return (
          <span key={i} style={{fontFamily: t.display, fontSize: size, fontWeight: 700, lineHeight: 1.15, letterSpacing: 0.5,
                                color: on ? t.accent : '#ffffff', opacity: said ? 1 : 0.55,
                                // each word keeps its own room, so the popped (bigger) word never runs into the next
                                margin: `0 ${size * 0.2}px`, transformOrigin: 'center',
                                transform: `scale(${on ? 1 + 0.12 * Math.min(1, wp) : 1})`, display: 'inline-block',
                                WebkitTextStroke: `${size * 0.1}px #05070d`, paintOrder: 'stroke fill',
                                textShadow: '0 8px 18px rgba(0,0,0,0.7)'}}>{tidy(w.w)}</span>
        );
      })}
    </div>
  );
};
