import React from 'react';
import {AbsoluteFill, Audio, Img, interpolate, spring, staticFile, useCurrentFrame, useVideoConfig, OffthreadVideo} from 'remotion';
import {resolveTheme, Theme} from '../theme';
import {Icon} from '../motion/icons';
import {Character} from '../motion/Character';
import {ObjectsContext, Thing, colorFor, shade} from './heroes';
import {MoodFx} from './Robot';
import {CastMember} from './Cast';
import {Conveyor, Race, Words} from './machines';
import {BigText, Burst, Grade, MoodLight, SpeedLines, Spotlight, Stamp, actorFx, screenShake} from './fx';
import {ZoomContext, useLabelScale} from './zoom';
import {CHECK_START, CHECK_STEP, Sends, actingFor, lookTarget} from './acts';
import {BodyMotion, Motion, MotionLayer, bodyMotion, handPoint, progress, sinkOf} from './motion';
import {WordCaptions} from './captions';
import {Backdrop, ForegroundBokeh, ScenesContext} from './sets';

// One continuous stage for the whole video. video/stage.py gives one full
// state per beat (sentence); this blends from each beat's state to the next:
// things that stay glide to their new place, new things pop in, removed
// things shrink away, the camera eases between framings, and each beat's
// drama (slams, stamps, bursts, spotlight, mood light, big words) plays on top.

type Actor = {x: number; y: number; w: number; h: number; kind: string; icon: string; label: string; n: number; z: number;
              hl: boolean; count?: number; value?: any; values?: number[]; labels?: string[]; role?: string; mood?: string;
              pose?: string; words?: string[]; lanes?: any[]; size?: string; tone?: number; cut?: boolean; prop?: string;
              costume?: any; held_by?: string; fill?: number; fill_color?: string; open?: boolean; enter?: string;
              sunk?: boolean};
type Link = {from: string; to: string; label: string; flow: string | null; speed?: string};
type Cam = {x: number; y: number; zoom: number};
type Fx = {type: string; id: string; mark?: string};
type State = {motions?: Motion[]; touched?: string[]; actors: Record<string, Actor>; links: Link[]; camera: Cam; host: string | null; caption: string | null;
              bigtext?: string | null; fx?: Fx[]; mood?: string; set?: string; area?: number; acts?: any[];
              shot?: 'wide'|'two-shot'|'close'|'insert'; on?: string|string[]; split?: string[];
              transition?: 'hard'|'whip-pan'|'smash-zoom'|'glitch-cut'; cut?: 'hard'|'whip-pan'|'smash-zoom'|'glitch-cut';
              scene?: string; scene_change?: boolean};
type Beat = {id: string; say: string; start_frame: number; frames: number; state: State};

const EMPTY: State = {actors: {}, links: [], camera: {x: 960, y: 540, zoom: 1}, host: null, caption: null, fx: [], mood: 'calm'};
const clamp = {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'} as const;
const lerp = (a: number, b: number, t: number) => a + (b - a) * t;
const ICON_Y = -34;
const NEW_DELAY = 4, NEW_STEP = 7;          // must match voice/sfx.py
// The very first frame of a Short is when people decide to swipe (owner, 2026-12-08, growth plan step 2): the
// opening's things are already part-way through their pop at frame 0 instead of appearing on an empty stage.
const OPENING_HEADSTART = 6;                 // frames of pop already done at frame 0 (must match voice/sfx.py)

const beatAt = (beats: Beat[], f: number) => {
  let b = 0;
  for (let i = 0; i < beats.length; i++) if (beats[i].start_frame <= f) b = i;
  return b;
};

// ---------------------------------------------------------------- camera
const camMove = (fps: number, t: number, from: Cam, to: Cam) => {
  const dist = Math.hypot(to.x - from.x, to.y - from.y);
  const frames = Math.round(Math.max(12, Math.min(24, 12 + dist / 180)));
  const q = Math.max(0, Math.min(1, t / Math.max(1, frames)));
  // Keep this critically-damped curve in sync with tools/camera_contract.py.
  const p = 1 - Math.exp(-8 * q) * (1 + 8 * q);
  return {x: lerp(from.x, to.x, p), y: lerp(from.y, to.y, p), zoom: Math.exp(lerp(Math.log(from.zoom), Math.log(to.zoom), p))};
};

// While a sentence plays the camera keeps creeping in (PUSH over the beat), so a long line never
// sits on a frozen frame. The next beat's move starts from wherever the push ended, so it's seamless.
const PUSH = 0.04;
const beatLen = (beats: Beat[], b: number) => (b + 1 < beats.length ? beats[b + 1].start_frame - beats[b].start_frame : beats[b].frames);
const pushAt = (t: number, len: number) => 1 + PUSH * Math.min(1, Math.max(0, t / Math.max(1, len)));

const cameraAt = (beats: Beat[], b: number, t: number, fps: number): Cam => {
  const target = beats[b].state.camera;
  const from = b === 0 ? {...target, zoom: target.zoom * 1.35} : cameraAt(beats, b - 1, beatLen(beats, b - 1), fps);
  const m = camMove(fps, t, from, target);
  return {...m, zoom: m.zoom * pushAt(t, beatLen(beats, b))};
};

const cameraFrame = (beats: Beat[], f: number, fps: number) => {
  const b = beatAt(beats, f);
  return cameraAt(beats, b, f - beats[b].start_frame, fps);
};

// ---------------------------------------------------------------- actors
type Live = Actor & {id: string; scale: number; opacity: number; flip: number; prevIcon: string; prevCount?: number; prevValues?: number[];
                     prevWords?: string[]; prevN: number; local: number; dim: number; appearAt: number; color: string; fx: string[];
                     moodChanged: boolean;
                     // acting (characters): pose/mood/prop for this moment, where they look, which way they face
                     poseNow?: string; moodNow?: string; propNow?: string; look?: [number, number]; facing?: number;
                     jitter?: number; recoil?: number; marks?: string[]; markAt?: number;
                     motion?: BodyMotion; fillNow?: number};

// Which way a character faces and where its eyes point, in a given beat's state.
const gaze = (state: State, before: State, id: string, frames: number) => {
  const me = state.actors[id];
  const acting = actingFor(state, id, 999, frames);
  const target = me ? lookTarget(state, before, id, acting) : null;
  const other = target ? state.actors[target] : null;
  if (!me || !other) return {facing: 1, look: [0, 0] as [number, number]};
  const dx = other.x - me.x, dy = other.y - me.y;
  return {facing: dx < 0 ? -1 : 1, look: [Math.min(1, Math.abs(dx) / 500), Math.max(-1, Math.min(1, dy / 400))] as [number, number]};
};

const liveActors = (prev: State, cur: State, t: number, fps: number, theme: Theme, prev2: State, frames: number,
                    opening = false): Live[] => {
  const out: Live[] = [];
  const fresh = Object.keys(cur.actors).filter((id) => !prev.actors[id]);
  const anyHl = (s: State) => Object.values(s.actors).some((a) => a.hl) || (s.fx || []).some((f) => f.type === 'spotlight');
  const focusIds = (s: State) => new Set([...Object.entries(s.actors).filter(([, a]) => a.hl).map(([k]) => k),
                                          ...(s.fx || []).filter((f) => f.type === 'spotlight').map((f) => f.id)]);
  // Things the camera would slice at the frame edge are faded out (stage.py marks them "cut").
  // What the sentence is about stays bright; the rest steps back a little (things held by it count as part of it).
  const aside = (s: State, id: string) => {
    const t = s.touched || [];
    const holder = s.actors[id]?.held_by;
    return t.length > 0 && Object.keys(s.actors).length > t.length && !t.includes(id) && !(holder && t.includes(holder));
  };
  const dimOf = (s: State, id: string) => (s.actors[id]?.cut ? 0 : anyHl(s) && !focusIds(s).has(id) ? 0.45 : aside(s, id) ? 0.6 : 1);
  const dimMix = interpolate(t, [0, 12], [0, 1], clamp);
  const move = spring({frame: t, fps, config: {damping: 14, stiffness: 85}});
  for (const [id, a] of Object.entries(cur.actors)) {
    const was = prev.actors[id];
    const k = fresh.indexOf(id);
    const delay = k < 0 ? 0 : opening ? k * NEW_STEP - OPENING_HEADSTART : NEW_DELAY + k * NEW_STEP;
    const arriving = !was && a.enter;                       // flies in from a side (an "add" with "enter")
    const pop = k < 0 || arriving ? 1 : spring({frame: t - delay, fps, config: {damping: 10, stiffness: 130}});
    const p = was ? move : 1;
    const slide = arriving ? 1 - spring({frame: t - delay, fps, config: {damping: 15, stiffness: 70}}) : 0;
    const [ex, ey] = a.enter === 'left' ? [-1300, 0] : a.enter === 'right' ? [1300, 0] : a.enter === 'top' ? [0, -1300] : a.enter === 'bottom' ? [0, 1300] : [0, 0];
    // A fallen thing stays low (video/stage.py "sunk"). In the sentence it falls, its fall motion takes it down
    // (motion.tsx bodyMotion), so it's placed low already; otherwise it eases down or back up between sentences.
    const sinkNow = a.sunk ? sinkOf(a.h) : 0;
    const fallsNow = (cur.motions || []).some((m: any) => m.type === 'fall' && m.id === id && !m.again);
    const sink = fallsNow || !was ? sinkNow : lerp(was.sunk ? sinkOf(was.h) : 0, sinkNow, p);
    out.push({
      ...a, id,
      x: (was ? lerp(was.x, a.x, p) : a.x) + ex * slide, y: (was ? lerp(was.y, a.y, p) : a.y) + ey * slide + sink,
      w: was ? lerp(was.w, a.w, p) : a.w, h: was ? lerp(was.h, a.h, p) : a.h,
      scale: pop, opacity: Math.min(1, Math.max(0, pop * 1.6)),
      flip: was && was.icon !== a.icon ? interpolate(t, [0, 18], [0, 180], clamp) : 180,
      prevIcon: was ? was.icon : a.icon, prevCount: was?.count, prevValues: was?.values, prevWords: was?.words, prevN: was ? was.n : 0,
      local: t, dim: lerp(prev.actors[id] ? dimOf(prev, id) : (a.cut ? 0 : 1), dimOf(cur, id), dimMix), appearAt: delay,
      color: colorFor(id, theme.accent, theme.accent2, a.tone), fx: (cur.fx || []).filter((f) => f.id === id).map((f) => f.type),
      moodChanged: Boolean(was && was.mood !== a.mood),
    });
    const live = out[out.length - 1];
    const acting = actingFor(cur, id, t, frames);
    live.jitter = acting.jitter;
    live.recoil = acting.recoil;
    const check = (cur.acts || []).find((c: any) => c.type === 'check' && c.id === id);
    if (check) { live.marks = check.marks; live.markAt = CHECK_START; }
    if (a.kind === 'character') {
      live.poseNow = acting.pose || a.pose;
      live.moodNow = acting.mood || a.mood;
      live.propNow = acting.prop || a.prop;
      const now = gaze(cur, prev, id, frames);
      const then = was ? gaze(prev, prev2, id, frames) : now;
      const turn = interpolate(t, [0, 10], [0, 1], clamp);
      // turning round squashes through side-on, like a cartoon turn
      live.facing = then.facing === now.facing ? now.facing : turn < 0.5 ? then.facing * (1 - turn * 2) : now.facing * (turn * 2 - 1);
      live.look = [lerp(then.look[0], now.look[0], turn), lerp(then.look[1], now.look[1], turn)];
    }
  }
  // the action grammar (video/motions.py): what each verb does to each thing, things riding in hands, poses
  const motions: Motion[] = cur.motions || [];
  const box = Object.fromEntries(out.map((l) => [l.id, l]));
  for (const live of out) {
    const was = prev.actors[live.id];
    live.motion = bodyMotion(motions, live.id, t, frames, box as any, Boolean(was?.open), Boolean(live.open));
    // the level inside it, played through this sentence's pours, fills and drains in order (it can fill, then drain)
    const levelling = motions.filter((m) => (m.type === 'pour' && m.into === live.id) || ((m.type === 'fill' || m.type === 'drain') && m.id === live.id));
    let level = was?.fill ?? 0;
    for (const m of levelling) {
      const target = m.type === 'drain' ? 0 : m.type === 'fill' ? (m.level ?? 0.8) : Math.min(1, level + 0.6);
      level = lerp(level, target, progress(m, t, frames));
    }
    live.fillNow = levelling.length ? level : lerp(was?.fill ?? 0, live.fill ?? 0, Math.min(1, t / 12));
    if (live.kind === 'character') {
      const holding = out.some((o) => o.held_by === live.id);
      const pouring = motions.some((m) => m.type === 'pour' && box[m.id]?.held_by === live.id && progress(m, t, frames) > 0
                                          && progress(m, t, frames) < 1);
      const verbPose = live.motion.pose;
      live.poseNow = verbPose || (pouring ? 'pour' : holding && (!live.poseNow || live.poseNow === 'talk') ? 'hold' : live.poseNow);
    }
  }
  for (const live of out) {
    const holder = live.held_by ? box[live.held_by] : null;
    if (!holder) continue;
    const hand = handPoint(holder as any);
    const grab = motions.find((m) => (m.type === 'hold' || m.type === 'give') && m.id === live.id);
    const was = prev.actors[live.id];
    const p = grab ? progress(grab, t, frames) : 1;
    const e = p < 0.5 ? 2 * p * p : 1 - Math.pow(-2 * p + 2, 2) / 2;
    const fromX = was ? was.x : live.x, fromY = was ? was.y : live.y;
    live.x = lerp(fromX, hand.x, e);
    const d = Math.min(live.w, live.h - 70) * 0.82;      // held from below: the thing sits just above the hand
    live.y = lerp(fromY, hand.y - d * 0.32, e) - Math.sin(Math.PI * p) * 120;
  }
  for (const [id, a] of Object.entries(prev.actors)) {
    if (cur.actors[id]) continue;
    const gone = interpolate(t, [0, 12], [1, 0], clamp);
    if (gone <= 0) continue;
    // leaving things shrink as they are (their words/bars/count don't replay their entrance)
    out.push({...a, id, hl: false, scale: gone, opacity: gone, flip: 180, prevIcon: a.icon, prevN: a.n, local: t, dim: 1, appearAt: -999,
              prevWords: a.words, prevValues: a.values, prevCount: a.count,
              color: colorFor(id, theme.accent, theme.accent2, a.tone), fx: [], moodChanged: false});
  }
  return out;
};

// Labels: a solid colour pill with white text, like a sticker on the thing.
const NameTag: React.FC<{text: string; t: Theme; color: string; size?: number}> = ({text, t, color, size: base = 38}) => {
  const size = base * useLabelScale();
  return text ? <div style={{marginTop: 18, padding: `${size * 0.22}px ${size * 0.62}px ${size * 0.26}px`, borderRadius: size * 0.5,
                      background: `linear-gradient(180deg, ${shade(color, 0.95)}, ${shade(color, 0.62)})`, fontFamily: t.font,
                      fontSize: size, fontWeight: 900, color: '#ffffff', letterSpacing: 0.4, whiteSpace: 'nowrap', lineHeight: 1.1,
                      textShadow: '0 2px 6px rgba(0,0,0,0.35)', boxShadow: '0 10px 24px rgba(0,0,0,0.45), inset 0 2px 0 rgba(255,255,255,0.3)'}}>{text}</div> : null;
};

// A liquid (or any level) inside a thing, rising or falling over its pour/fill/drain, with a moving surface.
const FillLevel: React.FC<{a: Live; d: number; frame: number}> = ({a, d, frame}) => {
  const level = a.fillNow ?? a.fill ?? 0;
  if (level <= 0.01) return null;
  const h = d * 0.6 * level;
  const c = a.fill_color || '#5aa9ff';
  return (
    <div style={{position: 'absolute', left: d * 0.2, right: d * 0.2, bottom: d * 0.16, height: h, borderRadius: `0 0 ${d * 0.12}px ${d * 0.12}px`,
                 overflow: 'hidden', opacity: 0.9, background: `linear-gradient(180deg, ${c}, ${shade(c, 0.6)})`, boxShadow: `inset 0 6px 0 ${shade(c, 1.3)}`}}>
      <svg width={d} height={20} viewBox={`0 0 ${d} 20`} style={{position: 'absolute', left: -d * 0.2 + Math.sin(frame / 9) * 12, top: -8}}>
        <path d={`M0 10 ${Array.from({length: 12}).map((_, i) => `Q${(i + 0.5) * d / 6} ${i % 2 ? 2 : 18} ${(i + 1) * d / 6} 10`).join(' ')} V20 H0Z`}
              fill={shade(c, 1.25)} opacity={0.8} />
      </svg>
    </div>
  );
};

const turned = (rot: number) => (rot ? {transform: `rotate(${rot}deg)`, transformOrigin: '50% 50%'} : {});

const ThingActor: React.FC<{a: Live; t: Theme; frame: number; rot?: number}> = ({a, t, frame, rot = 0}) => {
  const d = Math.min(a.w, a.h - 70) * 0.82;
  const showNew = a.flip >= 90;
  const angle = showNew ? a.flip - 180 : a.flip;
  const pulse = a.hl ? (Math.sin(frame / 5) + 1) / 2 : 0;
  return (
    <div style={{display: 'flex', flexDirection: 'column', alignItems: 'center'}}>
      <div style={{position: 'relative', width: d, height: d, ...turned(rot)}}>
        {a.hl ? <div style={{position: 'absolute', inset: -30 - pulse * 18, borderRadius: '50%',
                             background: `radial-gradient(circle, ${a.color}55, transparent 70%)`}} /> : null}
        <div style={{transform: `rotateY(${angle}deg)`}}>
          <Thing icon={showNew ? a.icon : a.prevIcon} color={a.color} size={d} f={frame} open={a.motion?.open ?? (a.open ? 1 : 0)} turn={a.motion?.turn || 0} />
        </div>
        <FillLevel a={a} d={d} frame={frame} />
      </div>
      {a.held_by ? null : <NameTag text={a.label} t={t} color={a.color} />}
    </div>
  );
};

const Cluster: React.FC<{a: Live; t: Theme; fps: number; frame: number; rot?: number}> = ({a, t, fps, frame, rot = 0}) => {
  const cols = Math.ceil(Math.sqrt(a.n));
  return (
    <div style={{display: 'flex', flexDirection: 'column', alignItems: 'center'}}>
      <div style={{display: 'grid', gridTemplateColumns: `repeat(${cols}, 112px)`, gap: 8, ...turned(rot)}}>
        {Array.from({length: a.n}).map((_, i) => {
          const isNew = i >= a.prevN;
          const s = isNew ? spring({frame: a.local - a.appearAt - (i - a.prevN) * 4, fps, config: {damping: 9, stiffness: 150}}) : 1;
          return <div key={i} style={{transform: `scale(${Math.max(0, s)}) translateY(${Math.sin(frame / 14 + i) * 4}px)`}}>
            <Thing icon={a.icon} color={i % 2 ? t.accent2 : a.color} size={104} f={frame + i * 9} /></div>;
        })}
      </div>
      <NameTag text={a.label} t={t} color={a.color} />
    </div>
  );
};

const CharacterActor: React.FC<{a: Live; t: Theme; frame: number; fps: number; seed: string; rot?: number}> = ({a, t, frame, fps, seed, rot = 0}) => {
  const mood = a.moodNow || a.mood || 'calm';
  const pose = a.poseNow || a.pose || 'talk';
  const hop = a.moodChanged ? Math.max(0, Math.sin(Math.min(1, a.local / 14) * Math.PI)) * 50 : 0;
  const shocked = mood === 'shocked' ? Math.max(0, Math.sin(Math.min(1, a.local / 10) * Math.PI)) * 70 : 0;
  const facing = a.facing ?? 1;
  const side = Math.max(0.12, Math.abs(facing)) * (facing < 0 ? -1 : 1);
  const bodyH = a.h - 70;
  return (
    <div style={{display: 'flex', flexDirection: 'column', alignItems: 'center', position: 'relative'}}>
      <div style={{position: 'absolute', left: '50%', top: bodyH - bodyH * 0.05, width: bodyH * 0.62, height: bodyH * 0.1,
                   marginLeft: -bodyH * 0.31, borderRadius: '50%', background: 'radial-gradient(ellipse, rgba(0,0,0,0.6), transparent 70%)',
                   transform: `scale(${1 - (hop + shocked) / 260})`}} />
      <div style={{position: 'relative', transform: `translateY(${-hop - shocked}px) rotate(${rot}deg)`, transformOrigin: '50% 50%'}}>
        <div style={{transform: `scaleX(${side})`}}>
          <CastMember role={a.role} look={a.costume} icon={a.icon} color={a.color} height={bodyH} f={frame} pose={pose} mood={mood}
                      lookAt={a.look} prop={a.propNow} act={a.local} />
        </div>
        <MoodFx mood={mood} f={frame} x={bodyH * 0.55} y={bodyH * 0.02} scale={bodyH / 560} />
      </div>
      <NameTag text={a.label} t={t} color={a.color} size={a.size === 'small' ? 32 : 40} />
    </div>
  );
};

const Bars: React.FC<{a: Live; t: Theme; fps: number}> = ({a, t, fps}) => {
  const vals = a.values || [];
  const from = a.prevValues || vals.map(() => 0);
  const g = spring({frame: a.local - a.appearAt - 6, fps, config: {damping: 12, stiffness: 55}});
  const now = vals.map((v, i) => lerp(from[i] ?? 0, v, g));
  const max = Math.max(...vals, ...from, 1);
  const best = vals.indexOf(Math.max(...vals));
  const decimals = vals.some((v) => v % 1) ? 1 : 0;       // 1.0 next to 2.5, not 1 next to 2.5
  return (
    <div style={{width: '100%', height: '100%', background: 'linear-gradient(180deg, rgba(14,22,38,0.82), rgba(6,10,20,0.82))', borderRadius: 30, border: `2px solid ${a.color}55`,
                 padding: '28px 40px', display: 'flex', flexDirection: 'column', boxShadow: '0 30px 70px rgba(0,0,0,0.45)'}}>
      <div style={{fontFamily: t.display, fontSize: 46, fontWeight: 600, color: t.text}}>{a.label}</div>
      <div style={{flex: 1, display: 'flex', alignItems: 'flex-end', gap: 40, marginTop: 10}}>
        {now.map((v, i) => (
          <div key={i} style={{flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'flex-end', height: '100%'}}>
            <div style={{fontFamily: t.display, fontSize: 58, fontWeight: 700, color: i === best ? t.gold : t.text}}>{v.toFixed(decimals)}{i === best && g > 0.95 ? 'x' : ''}</div>
            <div style={{width: '100%', height: `${(v / max) * 62}%`, borderRadius: '16px 16px 4px 4px',
                         background: `linear-gradient(180deg, ${shade(i === best ? t.good : a.color, 1.2)}, ${shade(i === best ? t.good : a.color, 0.6)})`,
                         boxShadow: i === best ? `0 0 40px ${t.good}88` : undefined}} />
            <div style={{fontSize: 34, fontWeight: 800, color: t.muted, marginTop: 10}}>{a.labels?.[i] ?? ''}</div>
          </div>
        ))}
      </div>
    </div>
  );
};

const Meter: React.FC<{a: Live; t: Theme; fps: number}> = ({a, t, fps}) => {
  const target = Number(a.value) || 0;
  const g = spring({frame: a.local - a.appearAt - 6, fps, config: {damping: 12, stiffness: 45}});
  const v = target * g, r = 200, cx = a.w / 2, cy = a.h - 110;
  const pt = (pct: number, rr: number) => [cx + rr * Math.cos(Math.PI * (1 - pct / 100)), cy - rr * Math.sin(Math.PI * (1 - pct / 100))];
  const [x0, y0] = pt(0, r), [x1, y1] = pt(Math.max(0.5, v), r), [nx, ny] = pt(v, r - 50);
  return (
    <div style={{width: '100%', height: '100%', position: 'relative'}}>
      <svg width={a.w} height={a.h} style={{position: 'absolute'}}>
        <path d={`M${x0} ${y0} A${r} ${r} 0 0 1 ${pt(100, r)[0]} ${pt(100, r)[1]}`} stroke={t.panel} strokeWidth={44} fill="none" strokeLinecap="round" />
        <path d={`M${x0} ${y0} A${r} ${r} 0 0 1 ${x1} ${y1}`} stroke={v > 70 ? t.bad : a.color} strokeWidth={44} fill="none" strokeLinecap="round" />
        <line x1={cx} y1={cy} x2={nx} y2={ny} stroke={t.text} strokeWidth={12} strokeLinecap="round" />
        <circle cx={cx} cy={cy} r={22} fill={t.accent2} />
      </svg>
      <div style={{position: 'absolute', left: 0, right: 0, top: cy + 30, textAlign: 'center'}}>
        <span style={{fontSize: 56, fontWeight: 900}}>{Math.round(v)}%</span>
        <span style={{fontSize: 34, color: t.muted, marginLeft: 16}}>{a.label}</span>
      </div>
    </div>
  );
};

const BoxActor: React.FC<{a: Live; t: Theme}> = ({a, t}) => (
  <div style={{width: '100%', height: '100%', borderRadius: 40, border: `5px solid ${a.color}`,
               background: `linear-gradient(160deg, ${shade(a.color, 0.35)}, rgba(8,10,18,0.85))`,
               boxShadow: `0 30px 80px rgba(0,0,0,0.5), 0 0 ${a.hl ? 80 : 30}px ${a.color}55`}}>
    <div style={{display: 'flex', alignItems: 'center', gap: 14, padding: '20px 30px', fontSize: 42, fontWeight: 900, color: a.color}}>
      <Icon name={a.icon.startsWith('obj:') ? a.icon.split('|')[1] || 'box' : a.icon} size={46} color={a.color} />{a.label}
    </div>
  </div>
);

const CountBubble: React.FC<{a: Live; t: Theme}> = ({a, t}) => {
  if (a.count === undefined || a.count === null) return null;
  const from = Number(a.prevCount ?? 0), to = Number(a.count);
  const v = Math.round(interpolate(a.local, [4, 34], [from, to], clamp));
  return (
    <div style={{position: 'absolute', right: 10, top: -10, minWidth: 84, height: 84, borderRadius: 42, background: t.accent2,
                 color: '#fff', fontSize: 44, fontWeight: 900, display: 'flex', alignItems: 'center', justifyContent: 'center',
                 padding: '0 18px', boxShadow: '0 8px 24px rgba(0,0,0,0.4)'}}>{v}</div>
  );
};

const ActorView: React.FC<{a: Live; t: Theme; fps: number; frame: number; seed: string}> = ({a, t, fps, frame, seed}) => {
  const still = a.kind === 'box' || a.kind === 'race' || a.kind === 'conveyor';
  const bob = still ? 0 : Math.sin(frame / 24 + a.x / 300) * 6;
  const hlScale = a.hl ? 1.08 : 1;
  const fx = actorFx(a.fx, a.local);
  const shiver = a.jitter ? Math.sin(a.local * 3.1) * 7 : 0;                      // being emptied (a haul's source)
  const recoil = a.recoil !== undefined ? 1 + 0.16 * Math.exp(-a.recoil / 6) * Math.cos(a.recoil / 1.8) : 1;   // hit by an arrival
  const mo = a.motion || {dx: 0, dy: 0, rot: 0, sx: 1, sy: 1, hidden: false, glow: null, open: 0, turn: 0};
  const glow = mo.glow ? `drop-shadow(0 0 ${30 + Math.sin(frame / 4) * 14}px ${mo.glow})` : '';
  let body: React.ReactNode;
  if (a.kind === 'box') body = <BoxActor a={a} t={t} />;
  else if (a.kind === 'bars') body = <Bars a={a} t={t} fps={fps} />;
  else if (a.kind === 'meter') body = <Meter a={a} t={t} fps={fps} />;
  else if (a.kind === 'character') body = <CharacterActor a={a} t={t} frame={frame} fps={fps} seed={seed} rot={mo.rot} />;
  else if (a.kind === 'words') body = <Words words={a.words || [a.label]} prev={a.prevWords} label={a.label} color={a.color} t={t}
                                             local={a.local} fps={fps} delay={a.appearAt} marks={a.marks} markAt={a.markAt} step={CHECK_STEP} />;
  else if (a.kind === 'race') body = <Race lanes={a.lanes || []} label={a.label} t={t} local={a.local} fps={fps} frame={frame} w={a.w} />;
  else if (a.kind === 'conveyor') body = <Conveyor words={a.words || []} label={a.label} t={t} frame={frame} w={a.w} color={a.color} />;
  else if (a.kind === 'number') body = (
    <div style={{textAlign: 'center'}}>
      <div style={{fontFamily: t.display, fontSize: 170, fontWeight: 700, color: a.color, lineHeight: 1, textShadow: `0 0 40px ${a.color}66`,
                   ...turned(mo.rot)}}>{String(a.value ?? '')}</div>
      <NameTag text={a.label} t={t} color={a.color} />
    </div>);
  else if (a.n > 1) body = <Cluster a={a} t={t} fps={fps} frame={frame} rot={mo.rot} />;
  else body = <ThingActor a={a} t={t} frame={frame} rot={mo.rot} />;
  const stretch = a.kind === 'box' || a.kind === 'bars' || a.kind === 'meter' || a.kind === 'race' || a.kind === 'conveyor';
  const rgb = fx.glitching ? 'drop-shadow(10px 0 0 rgba(255,0,80,0.85)) drop-shadow(-10px 0 0 rgba(0,220,255,0.85))' : '';
  // Turning (spin, tilt, pour) happens round the picture's own middle, so it turns in place instead of swinging round
  // a point below it, and name tags stay upright under it (owner, 2026-12-08). Things, characters and numbers turn
  // their own picture; panels without a separate tag (boxes, charts, word tiles) turn whole, round their middle.
  // Moving and squashing stay anchored low, near the floor.
  const ownTurn = !stretch && a.kind !== 'words';
  return (
    <div style={{position: 'absolute', left: a.x - a.w / 2, top: a.y - a.h / 2, width: a.w, height: a.h,
                 opacity: mo.hidden ? 0 : a.opacity * a.dim * fx.opacity, filter: [fx.filter, rgb, glow].filter(Boolean).join(' ') || undefined,
                 transform: `translate(${fx.dx + shiver + mo.dx}px, ${bob + mo.dy}px) `
                   + `scale(${a.scale * hlScale * fx.scale * recoil * mo.sx}, ${a.scale * hlScale * fx.scale * recoil * mo.sy})`,
                 transformOrigin: '50% 70%', perspective: 800}}>
      <div style={{position: 'absolute', inset: 0, display: 'flex', alignItems: stretch ? 'stretch' : 'center', justifyContent: 'center',
                   transform: mo.rot && !ownTurn ? `rotate(${mo.rot}deg)` : undefined, transformOrigin: '50% 50%'}}>
        {body}
        {a.kind !== 'box' ? <CountBubble a={a} t={t} /> : null}
      </div>
    </div>
  );
};

// ---------------------------------------------------------------- links (energy beams)
const anchor = (a: Live) => {
  if (a.kind === 'icon' && a.n <= 1) {
    const d = Math.min(a.w, a.h - 70) * 0.82;
    return {x: a.x, y: a.y + ICON_Y, hw: d / 2 + 18, hh: d / 2 + 18, round: true};
  }
  return {x: a.x, y: a.y, hw: a.w / 2 + 12, hh: a.h / 2 + 12, round: false};
};

const edge = (c: ReturnType<typeof anchor>, dx: number, dy: number) => {
  const len = Math.hypot(dx, dy) || 1;
  if (c.round) return [c.x + (dx / len) * c.hw, c.y + (dy / len) * c.hw];
  const s = Math.min(c.hw / Math.max(Math.abs(dx), 1e-6), c.hh / Math.max(Math.abs(dy), 1e-6));
  return [c.x + dx * s, c.y + dy * s];
};

const PERIOD: Record<string, number> = {slow: 95, normal: 50, fast: 20};

const Links: React.FC<{prev: State; cur: State; live: Record<string, Live>; t: Theme; local: number; frame: number}> =
  ({prev, cur, live, t, local, frame}) => {
  const key = (l: Link) => `${l.from}>${l.to}`;
  const had = new Set(prev.links.map(key));
  const has = new Set(cur.links.map(key));
  const all = [...cur.links, ...prev.links.filter((l) => !has.has(key(l)))];
  const packets: React.ReactNode[] = [];
  const paths = all.map((l) => {
    const A = live[l.from], B = live[l.to];
    if (!A || !B) return null;
    const ca = anchor(A), cb = anchor(B);
    const [x0, y0] = edge(ca, cb.x - ca.x, cb.y - ca.y);
    const [x1, y1] = edge(cb, ca.x - cb.x, ca.y - cb.y);
    const len = Math.hypot(x1 - x0, y1 - y0);
    const bend = Math.min(80, len * 0.14);
    const qx = (x0 + x1) / 2 + ((y0 - y1) / (len || 1)) * bend, qy = (y0 + y1) / 2 + ((x1 - x0) / (len || 1)) * bend;
    const at = (q: number) => [(1 - q) ** 2 * x0 + 2 * (1 - q) * q * qx + q * q * x1, (1 - q) ** 2 * y0 + 2 * (1 - q) * q * qy + q * q * y1];
    const isNew = !had.has(key(l)), gone = !has.has(key(l));
    const start = isNew ? Math.max(A.appearAt, B.appearAt) + 10 : 0;
    const grow = isNew ? interpolate(local, [start, start + 14], [0, 1], clamp) : 1;
    const fade = gone ? interpolate(local, [0, 10], [1, 0], clamp) : 1;
    const alpha = Math.min(A.opacity, B.opacity) * fade * Math.min(A.dim, B.dim) ** 0.5;
    if (grow <= 0 || alpha <= 0) return null;
    const period = PERIOD[l.speed || 'normal'] || 50;
    const color = l.speed === 'slow' ? t.warn : l.speed === 'fast' ? t.good : A.color;
    const [ex, ey] = at(grow);
    const [tx, ty] = at(Math.max(0, grow - 0.02));
    const ang = (Math.atan2(ey - ty, ex - tx) * 180) / Math.PI;
    const d = `M${x0} ${y0} Q${qx} ${qy} ${x1} ${y1}`;
    if (grow >= 1 && !gone) {
      // one packet per ~260px of beam, so short links don't pile packets on top of each other
      const count = Math.max(1, Math.min(l.speed === 'fast' ? 4 : l.speed === 'slow' ? 2 : 3, Math.floor(len / 260)));
      for (let k = 0; k < count; k++) {
        const q = ((frame / period + k / count) % 1);
        const [px, py] = at(q);
        const vis = alpha * Math.sin(Math.PI * q) ** 0.4;
        if (l.speed === 'fast') {
          for (let tr = 1; tr <= 3; tr++) {
            const [sx, sy] = at(Math.max(0, q - tr * 0.025));
            packets.push(<div key={`${key(l)}-${k}-t${tr}`} style={{position: 'absolute', left: sx - 14, top: sy - 14, width: 28, height: 28,
                                                                     borderRadius: 14, background: color, opacity: vis * (0.5 - tr * 0.13)}} />);
          }
        }
        packets.push(
          <div key={`${key(l)}-${k}`} style={{position: 'absolute', left: px - 32, top: py - 32, width: 64, height: 64, borderRadius: 32,
                                               background: 'rgba(8,12,22,0.92)', border: `4px solid ${color}`, display: 'flex', alignItems: 'center',
                                               justifyContent: 'center', opacity: vis, boxShadow: `0 0 26px ${color}aa`,
                                               transform: `scale(${0.75 + 0.3 * Math.sin(Math.PI * q)})`}}>
            {l.flow ? <Icon name={l.flow} size={32} color={color} stroke={2.4} /> : <div style={{width: 18, height: 18, borderRadius: 9, background: color}} />}
          </div>);
      }
    }
    const [mx, my] = at(0.5);
    return (
      <g key={key(l)} opacity={alpha}>
        <path d={d} stroke={color} strokeOpacity={0.22} strokeWidth={34} fill="none" strokeLinecap="round" strokeDasharray={`${len * grow * 1.1} 99999`} />
        <path d={d} stroke={color} strokeWidth={9} fill="none" strokeLinecap="round" strokeDasharray={`${len * grow * 1.1} 99999`} />
        {grow >= 1 ? <path d={d} stroke="#ffffff" strokeOpacity={0.85} strokeWidth={5} fill="none" strokeLinecap="round"
                           strokeDasharray="30 90" strokeDashoffset={-(frame * 120) / period} /> : null}
        <g transform={`translate(${ex} ${ey}) rotate(${ang})`}><path d="M-34 -24 L8 0 L-34 24 Z" fill={color} /></g>
        {l.label && grow >= 1 ? (
          <g transform={`translate(${mx} ${my - 40})`}>
            <rect x={-l.label.length * 12 - 24} y={-32} width={l.label.length * 24 + 48} height={60} rx={30} fill="rgba(8,10,18,0.85)" stroke={color} strokeWidth={3} />
            <text x={0} y={10} fill={t.text} fontSize={32} fontWeight={900} textAnchor="middle" fontFamily={t.font}>{l.label}</text>
          </g>
        ) : null}
      </g>
    );
  });
  return (
    <>
      <svg style={{position: 'absolute', left: 0, top: 0, overflow: 'visible'}} width={1} height={1}>{paths}</svg>
      {packets}
    </>
  );
};

// ---------------------------------------------------------------- screen layer
const Host: React.FC<{prev: State; cur: State; local: number; fps: number; t: Theme; seed: string}> = ({prev, cur, local, fps, t, seed}) => {
  const was = prev.host, now = cur.host;
  if (!was && !now) return null;
  const inOut = spring({frame: local, fps, config: {damping: 16, stiffness: 70}});
  const shown = now ? (was ? 1 : inOut) : 1 - interpolate(local, [0, 14], [0, 1], clamp);
  if (shown <= 0.001) return null;
  return (
    <div style={{position: 'absolute', left: -40 - (1 - shown) * 520, bottom: -30}}>
      <Character pose={now || was || 'talk'} from={was || undefined} mix={interpolate(local, [0, 14], [0, 1], clamp)}
                 seed={seed} shirt={t.accent} height={700} />
    </div>
  );
};

const Caption: React.FC<{prev: State; cur: State; local: number; fps: number; t: Theme; portrait?: boolean}> =
  ({prev, cur, local, fps, t, portrait}) => {
  const text = cur.caption || (local < 10 ? prev.caption : null);
  if (!text) return null;
  const s = cur.caption ? spring({frame: local - 8, fps, config: {damping: 10, stiffness: 130}}) : 1 - local / 10;
  return (
    <div style={{position: 'absolute', left: cur.host ? 420 : 0, right: 0, ...(portrait ? {top: 120} : {bottom: 90}),
                 display: 'flex', justifyContent: 'center'}}>
      <div style={{display: 'flex', alignItems: 'center', gap: 22, background: 'rgba(6,10,18,0.82)', color: '#ffffff',
                   fontFamily: t.display, fontSize: portrait ? 54 : 64, fontWeight: 600, letterSpacing: 0.5, padding: '20px 48px 22px 30px', borderRadius: 26,
                   border: `2px solid ${t.accent}55`, transform: `scale(${Math.max(0, s)})`,
                   boxShadow: `0 20px 50px rgba(0,0,0,0.55), 0 0 40px ${t.accent}22`}}>
        <div style={{width: 12, alignSelf: 'stretch', borderRadius: 6, background: `linear-gradient(180deg, ${t.accent}, ${t.accent2})`}} />
        {text}
      </div>
    </div>
  );
};

// Branding. The video opens straight on the hook (no logo first, owner's call 2026-12-01): a small
// mark fades into the top-left corner after the first second, and the full logo closes the video
// on its own end card (timeline "outro_frames", set by voice/timeline.py OUTRO).
// The Short's series (script/series.py), beside the corner mark during the hook, so viewers recognise the format.
const SeriesTag: React.FC<{name: string; frame: number; t: Theme}> = ({name, frame, t}) => {
  const o = interpolate(frame, [6, 16, 112, 128], [0, 1, 1, 0], clamp);
  if (o <= 0) return null;
  return (
    <div style={{position: 'absolute', top: 44, left: 158, opacity: o, transform: `translateX(${(1 - o) * -24}px)`,
                 fontFamily: t.font, fontSize: 26, fontWeight: 900, letterSpacing: 2, color: t.accent, padding: '6px 16px',
                 borderRadius: 999, background: 'rgba(6,10,18,0.62)', border: `2px solid ${t.accent}66`, whiteSpace: 'nowrap',
                 pointerEvents: 'none'}}>{name.toUpperCase()}</div>
  );
};

// The comment question (YouTube's analysis, owner 2026-12-09: 0 comments because nothing invites one), on screen
// over the last sentence, which asks it out loud (owner, 2026-12-17: Shorts end on a question, then subscribe).
const QuestionTag: React.FC<{text: string; frame: number; from: number; to: number; t: Theme}> = ({text, frame, from, to, t}) => {
  const o = interpolate(frame, [from, from + 10, to - 8, to], [0, 1, 1, 0], clamp);
  if (o <= 0) return null;
  return (
    <div style={{position: 'absolute', top: 150, left: '7%', width: '86%', display: 'flex', justifyContent: 'center',
                 opacity: o, transform: `translateY(${(1 - o) * -18}px)`, pointerEvents: 'none'}}>
      <div style={{fontFamily: t.font, fontSize: 40, fontWeight: 900, lineHeight: 1.2, color: t.text, textAlign: 'center',
                   padding: '14px 26px', borderRadius: 26, background: 'rgba(6,10,18,0.72)', border: `3px solid ${t.accent}`,
                   boxShadow: '0 8px 24px rgba(0,0,0,0.45)'}}>
        <span style={{color: t.accent}}>{'\u{1F4AC} '}</span>{text}
      </div>
    </div>
  );
};

const SplitScreen: React.FC<{ids: string[]; live: Record<string, Live>; t: Theme; frame: number; fps: number; seed: string;
                             motions: Motion[]; local: number; frames: number}> =
  ({ids, live, t, frame, fps, seed, motions, local, frames}) => {
  const shown = ids.filter((id) => live[id]);
  if (shown.length < 2) return null;
  const {width, height} = useVideoConfig();
  return <AbsoluteFill style={{pointerEvents: 'none'}}>
    <div style={{position: 'absolute', inset: 0, display: 'flex', background: t.bg}}>
      {shown.map((id, i) => {
        const paneW = width / shown.length;
        // A split is a set of portrait close-ups, not three miniature wide
        // shots.  The old pane-width cap made a 460px icon only ~16% of a
        // 1920px pane.  Give the subject the height contract first; the pane
        // itself clips only the deliberately oversized background dressing.
        const scale = Math.max(1.48, Math.min(1.6, height / (live[id].h + 180)));
        const bounds = {x: live[id].x - paneW / (2 * scale), y: live[id].y - height / (2 * scale),
                        w: paneW / scale, h: height / scale};
        return <div key={id} style={{position: 'relative', flex: 1, overflow: 'hidden',
                                               background: i % 2 ? `${t.accent2}18` : `${t.accent}18`}}>
        {/* Each pane gets a camera centred on its own subject.  Do not reuse
            the main world transform: that was the old divider-only split. */}
        <div style={{position: 'absolute', left: 0, top: 0, width: 1920, height: 1080,
                     transform: `translate(${paneW / 2 - live[id].x * scale}px, ${height / 2 - live[id].y * scale}px) scale(${scale})`, transformOrigin: '0 0'}}>
          <ActorView a={live[id]} t={t} fps={fps} frame={frame} seed={seed} />
          <MotionLayer motions={motions.filter((m) => m.id === id)} live={{[id]: live[id]} as any} local={local} frames={frames}
                       t={t} seed={`${seed}|split|${id}`} frameBounds={bounds} />
        </div>
      </div>;
      })}
    </div>
    {shown.slice(0, -1).map((id, i) => <div key={`line-${id}`} style={{position: 'absolute', left: `${((i + 1) / shown.length) * 100}%`, top: 0, bottom: 0,
      width: 8, background: t.text, boxShadow: `0 0 24px ${t.accent}`, transform: shown.length === 2 ? 'skewX(-7deg)' : undefined}} />)}
    {shown.map((id, i) => <div key={`tag-${id}`} style={{position: 'absolute', top: '13%', left: `${(i + 0.5) * 100 / shown.length}%`, transform: 'translateX(-50%)',
      padding: '12px 24px', borderRadius: 999, background: 'rgba(6,10,18,0.76)', border: `2px solid ${t.text}99`, color: t.text,
      fontFamily: t.font, fontSize: 34, fontWeight: 900}}>{live[id].label}</div>)}
  </AbsoluteFill>;
};

const ShotTransition: React.FC<{kind?: string; local: number; t: Theme; scene?: boolean}> = ({kind, local, t, scene}) => {
  if ((!kind && !scene) || (kind === 'hard' && !scene) || local > 34) return null;
  // Boundary effects must clear before the 25% audit checkpoint (~0.3 s).
  const p = interpolate(local, [0, 8], [1, 0], clamp);
  if (scene) return <AbsoluteFill style={{background: `radial-gradient(circle, ${t.accent}55, ${t.bg} 72%)`,
    opacity: p, mixBlendMode: 'screen', pointerEvents: 'none'}} />;
  if (kind === 'whip-pan') return <AbsoluteFill style={{background: `linear-gradient(90deg, transparent, ${t.accent}55, transparent)`, opacity: p,
    transform: `translateX(${(1 - p) * 1800}px)`, filter: 'blur(18px)', pointerEvents: 'none'}} />;
  if (kind === 'glitch-cut') return <AbsoluteFill style={{background: `repeating-linear-gradient(0deg, ${t.accent}66 0 5px, transparent 5px 13px)`, opacity: p * 0.8,
    mixBlendMode: 'screen', pointerEvents: 'none'}} />;
  return <AbsoluteFill style={{background: `radial-gradient(circle at 50% 50%, transparent 0 18%, ${t.bg} 48%)`, opacity: p,
    transform: kind === 'smash-zoom' ? `scale(${1 + (1 - p) * 0.12})` : undefined, pointerEvents: 'none'}} />;
};

// A film's labels ("20 W", "CAT 98%"): flat tags drawn over the 3D video where their object is on screen (Blender
// works out the positions), always crisp, the same size, kept inside the safe area above the captions.
const FilmLabels: React.FC<{labels: any[]; frame: number; fps: number; w: number; h: number; t: Theme; portrait?: boolean}> =
  ({labels, frame, fps, w, h, t, portrait}) => {
  const now = frame / fps;
  const size = portrait ? 44 : 34;
  return <>{(labels || []).map((l, i) => {
    const pts: number[][] = l.pts || [];
    if (!pts.length || now < pts[0][0] || now > pts[pts.length - 1][0]) return null;
    let k = 0;
    while (k + 1 < pts.length && pts[k + 1][0] <= now) k++;
    const a = pts[k], b = pts[Math.min(k + 1, pts.length - 1)];
    const u = b[0] > a[0] ? (now - a[0]) / (b[0] - a[0]) : 0;
    const x = Math.min(0.86, Math.max(0.14, a[1] + (b[1] - a[1]) * u)) * w;
    const y = Math.min(0.66, Math.max(0.16, a[2] + (b[2] - a[2]) * u)) * h;
    const o = Math.min(interpolate(now - pts[0][0], [0, 0.25], [0, 1], clamp),
                       interpolate(pts[pts.length - 1][0] - now, [0, 0.25], [0, 1], clamp));
    return <div key={`fl-${i}`} style={{position: 'absolute', left: x, top: y, transform: `translate(-50%, -100%) scale(${0.85 + 0.15 * o})`,
      opacity: o, padding: `${size * 0.2}px ${size * 0.5}px`, borderRadius: 999, background: 'rgba(6,10,18,0.78)',
      border: `3px solid ${t.accent}`, color: '#fff', fontFamily: t.font, fontWeight: 800, fontSize: size, whiteSpace: 'nowrap',
      boxShadow: '0 6px 18px rgba(0,0,0,0.45)', pointerEvents: 'none'}}>{String(l.text)}</div>;
  })}</>;
};

// "Subscribe for more": once, a little before the middle, at the start of a line, in the top band (empty in the
// films; the subject is framed in the middle and the captions sit lower), small and quick, never over the action.
export const subscribeAt = (starts: number[], total: number, fps: number, outro: number) => {
  const end = total - outro - fps * 4;
  const s = starts.find((f) => f >= total * 0.4 && f <= end);
  return s !== undefined ? s + Math.round(fps * 0.4) : Math.round(total * 0.45);
};
const SubscribePop: React.FC<{frame: number; at: number; fps: number; t: Theme; portrait?: boolean; hide?: boolean}> =
  ({frame, at, fps, t, portrait, hide}) => {
  const o = frame - at;
  const len = Math.round(fps * 3);
  if (o < 0 || o > len) return null;
  const inn = spring({frame: o, fps, config: {damping: 12, stiffness: 140}});
  const out = interpolate(o, [len - 8, len], [1, 0], clamp);
  const vis = Math.min(inn, out) * (hide ? 0 : 1);
  const press = o > fps * 0.9 && o < fps * 1.2 ? 0.9 : 1;               // the button gets "pressed"
  const done = o >= fps * 1.2;
  const ring = done ? Math.sin((o - fps * 1.2) * 1.1) * 18 * interpolate(o - fps * 1.2, [0, fps], [1, 0], clamp) : 0;
  const size = portrait ? 46 : 34;
  return (
    <div style={{position: 'absolute', top: portrait ? 150 : 40, left: 0, right: portrait ? 0 : 60, display: 'flex',
                 justifyContent: portrait ? 'center' : 'flex-end', pointerEvents: 'none', opacity: vis,
                 transform: `translateY(${(1 - inn) * -60}px)`}}>
      <div style={{display: 'flex', alignItems: 'center', gap: size * 0.4, padding: `${size * 0.22}px ${size * 0.3}px`,
                   borderRadius: 999, background: 'rgba(6,10,18,0.72)', boxShadow: '0 6px 24px rgba(0,0,0,0.45)',
                   fontFamily: t.font, fontSize: size * 0.62, color: '#fff', fontWeight: 800}}>
        <div style={{padding: `${size * 0.18}px ${size * 0.5}px`, borderRadius: 999, transform: `scale(${press})`,
                     background: done ? '#3f3f46' : '#ff0033', color: '#fff', letterSpacing: 0.5}}>
          {done ? 'SUBSCRIBED' : 'SUBSCRIBE'}
        </div>
        <svg width={size * 0.8} height={size * 0.8} viewBox="0 0 24 24" style={{transform: `rotate(${ring}deg)`}}>
          <path d="M12 2a1.5 1.5 0 0 0-1.5 1.5v.6A6 6 0 0 0 6 10v4.5L4 17v1h16v-1l-2-2.5V10a6 6 0 0 0-4.5-5.9v-.6A1.5 1.5 0 0 0 12 2zm-2 17a2 2 0 0 0 4 0z"
                fill="#facc15" />
        </svg>
        <span style={{paddingRight: size * 0.3, opacity: 0.92}}>for more</span>
      </div>
    </div>
  );
};

const Chrome: React.FC<{t: Theme; chapters: any[]; frame: number; fps: number; total: number; outro: number; portrait?: boolean;
                         w: number; h: number}> =
  ({t, chapters, frame, fps, total, outro, portrait, w, h}) => {
  const now = frame / fps;
  const current = [...(chapters || [])].reverse().find((c) => now >= c.start);
  const outroStart = total - outro;
  const o = frame - outroStart;
  const inOutro = outro > 0 && o >= 0;
  const markIn = interpolate(frame, [24, 40], [0, 1], clamp) * (inOutro ? interpolate(o, [0, 8], [1, 0], clamp) : 1);
  return (
    <AbsoluteFill style={{pointerEvents: 'none'}}>
      {markIn > 0 ? (
        <div style={{position: 'absolute', top: 30, left: 52, display: 'flex', gap: 18, alignItems: 'center', opacity: markIn}}>
          <Img src={staticFile('brand_mark.png')} style={{width: 86, filter: 'drop-shadow(0 4px 10px rgba(0,0,0,0.5))'}} />
          {current && !portrait ? <div style={{fontFamily: t.font, fontSize: 26, fontWeight: 800, color: t.text, opacity: 0.8, letterSpacing: 0.6,
                                  padding: '6px 16px', borderRadius: 999, background: 'rgba(6,10,18,0.55)'}}>{current.title}</div> : null}
        </div>
      ) : null}
      {!inOutro ? (portrait ? null : <>
        <div style={{position: 'absolute', left: 0, bottom: 0, height: 6, width: '100%', background: t.panel}} />
        <div style={{position: 'absolute', left: 0, bottom: 0, height: 6, background: `linear-gradient(90deg, ${t.accent}, ${t.accent2})`,
                     width: `${(frame / Math.max(1, outroStart)) * 100}%`}} />
      </>) : <EndCard t={t} o={o} fps={fps} length={outro} cx={w / 2} cy={h / 2 - 54} />}
    </AbsoluteFill>
  );
};

// The video's last frame is this card with the logo on it (no fade-out: the video ends ON the logo).
const EndCard: React.FC<{t: Theme; o: number; fps: number; length: number; cx: number; cy: number}> = ({t, o, fps, cx, cy}) => {
  const cover = interpolate(o, [0, 14], [0, 1], clamp);
  const pop = spring({frame: o - 8, fps, config: {damping: 13, stiffness: 90}});
  const ring = o - 12;
  return (
    <AbsoluteFill>
      <AbsoluteFill style={{background: `radial-gradient(ellipse at 50% 45%, ${t.bg2}, ${t.bg} 72%)`, opacity: cover}} />
      <AbsoluteFill style={{background: `radial-gradient(circle at 50% 45%, ${t.accent}22, transparent 38%)`, opacity: cover}} />
      {ring >= 0 && ring < 40 ? (
        <div style={{position: 'absolute', left: cx - (60 + ring * 22), top: cy - (60 + ring * 22), width: 2 * (60 + ring * 22),
                     height: 2 * (60 + ring * 22), borderRadius: '50%', border: `${Math.max(1, 10 - ring / 4)}px solid ${t.accent}`,
                     opacity: Math.max(0, 0.7 - ring / 40)}} />
      ) : null}
      <AbsoluteFill style={{alignItems: 'center', justifyContent: 'center'}}>
        <Img src={staticFile('brand_full.png')} style={{width: 620, marginTop: -60, opacity: Math.min(1, pop * 1.4),
                                                        transform: `scale(${0.72 + 0.28 * pop})`,
                                                        filter: `drop-shadow(0 0 ${36 + 14 * Math.sin(o / 9)}px ${t.accent}55)`}} />
      </AbsoluteFill>
    </AbsoluteFill>
  );
};

// ---------------------------------------------------------------- the reel
export const Reel: React.FC<any> = (props) => {
  const frame = useCurrentFrame();
  const {fps, durationInFrames, width: W, height: H} = useVideoConfig();
  const t = resolveTheme(props.theme);
  // where the stage sits on screen (video/stage.py VIEWS): the whole frame for widescreen, the middle band for a Short
  const portrait = props.aspect === 'portrait';
  const view = props.view || {cx: 960, cy: 540, w: 1920, h: 1080};
  const beats: Beat[] = props.beats || [];
  if (!beats.length) return <AbsoluteFill style={{background: t.bg}} />;
  const seed = String(props.title || 'omnitek');
  const b = beatAt(beats, frame);
  const cur = beats[b].state;
  const prev = b > 0 ? beats[b - 1].state : EMPTY;
  const local = frame - beats[b].start_frame;
  const cam = cameraAt(beats, b, local, fps);
  const before = frame > 0 ? cameraFrame(beats, frame - 1, fps) : cam;
  const camSpeed = Math.hypot((cam.x - before.x) * cam.zoom, (cam.y - before.y) * cam.zoom) + Math.abs(Math.log(cam.zoom / before.zoom)) * 1400;
  const shake = screenShake(cur, local);
  const drift = {x: cam.x + Math.sin(frame / 110) * 14 / cam.zoom, y: cam.y + Math.cos(frame / 130) * 10 / cam.zoom,
                 zoom: cam.zoom * (1 + Math.sin(frame / 150) * 0.012)};
  const prev2 = b > 1 ? beats[b - 2].state : EMPTY;
  const live = liveActors(prev, cur, local, fps, t, prev2, beats[b].frames, b === 0);
  const byId = Object.fromEntries(live.map((a) => [a.id, a]));
  const splitActive = (cur.split || []).filter((id) => byId[id]).length >= 2;
  const boxes = live.filter((a) => a.kind === 'box').sort((p, q) => p.z - q.z);
  const things = live.filter((a) => a.kind !== 'box').sort((p, q) => (p.z - q.z) || (p.held_by ? 1 : 0) - (q.held_by ? 1 : 0));
  const toScreen = (a: Live) => ({x: view.cx + (a.x - drift.x) * drift.zoom + shake.x, y: view.cy + (a.y - drift.y) * drift.zoom + shake.y,
                                  r: Math.max(a.w, a.h) * drift.zoom * 0.72});
  const spot = (cur.fx || []).find((f) => f.type === 'spotlight' && byId[f.id]);
  const spotPrev = !spot ? (prev.fx || []).find((f) => f.type === 'spotlight' && byId[f.id]) : null;
  return (
    <ObjectsContext.Provider value={props.objects || {}}>
    <ScenesContext.Provider value={props.scenes || {}}>
    <AbsoluteFill data-shot={cur.shot || 'wide'} data-shot-on={Array.isArray(cur.on) ? cur.on.join(',') : (cur.on || '')}
      data-scene={cur.scene || cur.set || ''}
      style={{fontFamily: t.font, fontWeight: 800, color: t.text, overflow: 'hidden'}}>
      {props.film ? <OffthreadVideo src={staticFile(props.film)} muted
        style={{position: 'absolute', left: 0, top: 0, width: '100%', height: '100%', objectFit: 'cover'}} /> : <>
      {portrait ? (
        // the widescreen backdrop, scaled to cover the tall frame (it's blurred scenery, so the crop is fine)
        <div style={{position: 'absolute', left: (W - 1920 * (H / 1080)) / 2, top: 0, width: 1920, height: 1080,
                     transform: `scale(${H / 1080})`, transformOrigin: '0 0'}}>
          <Backdrop t={t} cam={drift} frame={frame} mood={cur.mood || 'calm'} set={cur.set || 'circuit'} prevSet={prev.set} local={local} />
        </div>
      ) : <Backdrop t={t} cam={drift} frame={frame} mood={cur.mood || 'calm'} set={cur.set || 'circuit'} prevSet={prev.set} local={local} />}
      <div style={{position: 'absolute', left: 0, top: 0, width: 1, height: 1, transformOrigin: '0 0',
                   transform: `translate(${view.cx - drift.x * drift.zoom + shake.x}px, ${view.cy - drift.y * drift.zoom + shake.y}px) scale(${drift.zoom})`}}>
        <ZoomContext.Provider value={drift.zoom}>
        {!splitActive ? <>
          {boxes.map((a) => <ActorView key={a.id} a={a} t={t} fps={fps} frame={frame} seed={seed} />)}
          <Links prev={prev} cur={cur} live={byId} t={t} local={local} frame={frame} />
          {things.map((a) => <ActorView key={a.id} a={a} t={t} fps={fps} frame={frame} seed={seed} />)}
          <Sends state={cur} live={byId} local={local} frames={beats[b].frames} t={t} seed={`${seed}|${b}`} />
          <MotionLayer motions={cur.motions || []} live={byId as any} local={local} frames={beats[b].frames} t={t} seed={`${seed}|${b}`}
                       frameBounds={{x: drift.x - view.w / (2 * drift.zoom), y: drift.y - view.h / (2 * drift.zoom),
                                     w: view.w / drift.zoom, h: view.h / drift.zoom}} />
        </> : null}
        {(cur.fx || []).filter((f) => f.type === 'burst' && byId[f.id]).map((f) => (
          <Burst key={`b-${f.id}`} x={byId[f.id].x} y={byId[f.id].y} local={local} colors={[t.gold, t.good, t.accent, t.accent2, '#ffffff']} />
        ))}
        {(cur.fx || []).filter((f) => f.type === 'stamp' && byId[f.id]).map((f) => (
          <Stamp key={`s-${f.id}`} x={byId[f.id].x + byId[f.id].w / 2 + 40} y={byId[f.id].y - byId[f.id].h / 2 - 20} mark={f.mark || 'yes'} local={local} fps={fps} t={t} />
        ))}
        </ZoomContext.Provider>
      </div>
      <ForegroundBokeh cam={drift} frame={frame} t={t} />
      {splitActive ? <SplitScreen ids={cur.split || []} live={byId} t={t} frame={frame} fps={fps} seed={seed}
                                  motions={cur.motions || []} local={local} frames={beats[b].frames} /> : null}
      {spot ? <Spotlight {...toScreen(byId[spot.id])} local={local} /> : null}
      {spotPrev ? <Spotlight {...toScreen(byId[spotPrev.id])} local={local} out /> : null}
      <MoodLight from={prev.mood || 'calm'} to={cur.mood || 'calm'} local={local} frame={frame} t={t} />
      <SpeedLines speed={camSpeed} dirX={cam.x - before.x} frame={frame} />
      {/* state.camera is the rendered result of shot/on; cut and scene are the
          boundary effects, while splitActive renders independent pane cameras. */}
      <ShotTransition kind={cur.cut || cur.transition} local={local} t={t} scene={cur.scene_change} />
      <Host prev={prev} cur={cur} local={local} fps={fps} t={t} seed={seed} />
      {cur.bigtext ? <BigText text={cur.bigtext} local={local} frames={beats[b].frames} t={t}
                              top={portrait ? 230 : 120} size={portrait ? 108 : 140} /> : null}
      <Caption prev={prev} cur={cur} local={local} fps={fps} t={t} portrait={portrait} />
      </>}
      <WordCaptions words={props.captions || []} frame={frame} fps={fps} t={t} top={view.cy + view.h / 2 + 50} size={portrait ? 84 : 60} />
      <Grade frame={frame} />
      {props.film ? <FilmLabels labels={props.film_labels || []} frame={frame} fps={fps} w={W} h={H} t={t} portrait={portrait} /> : null}
      {/* the hook card: big words on screen from the very first frame for ~1.7 s (owner, 2026-12-22) */}
      {props.film && props.hook_text && frame < 52 ? <BigText text={String(props.hook_text)} local={frame + 6} frames={52} t={t}
                                                               top={portrait ? 230 : 120} size={portrait ? 104 : 140} /> : null}
      <SubscribePop frame={frame} fps={fps} t={t} portrait={portrait} hide={!props.film && !!cur.bigtext}
                    at={subscribeAt(beats.map((x) => x.start_frame), durationInFrames, fps, Number(props.timeline?.outro_frames) || 0)} />
      <Chrome t={t} chapters={props.chapters} frame={frame} fps={fps} total={durationInFrames}
              outro={Number(props.timeline?.outro_frames) || 0} portrait={portrait} w={W} h={H} />
      {portrait && props.series ? <SeriesTag name={String(props.series)} frame={frame} t={t} /> : null}
      {portrait && props.question && beats.length ? (
        <QuestionTag text={String(props.question)} frame={frame} from={beats[beats.length - 1].start_frame}
                     to={durationInFrames} t={t} />
      ) : null}
      {props.audio ? <Audio src={staticFile(props.audio)} /> : null}
    </AbsoluteFill>
    </ScenesContext.Provider>
    </ObjectsContext.Provider>
  );
};
