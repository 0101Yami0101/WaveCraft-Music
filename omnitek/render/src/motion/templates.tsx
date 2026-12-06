import React, {createContext, useContext} from 'react';
import {AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig} from 'remotion';
import {useSceneConfig} from './length';
import {Theme} from '../theme';
import {Badge, Icon, usePop} from './icons';
import {Character, ThoughtDots} from './Character';

// The motion templates the script fills in (script/scenes.py: explain, flow,
// count, versus, meter, orbit, character). Words stay short; the movement
// carries the picture while the narration explains.

export const HostContext = createContext<string>('omnitek');

const clamp = {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'} as const;
const colorAt = (t: Theme, i: number) => (i % 2 ? t.accent2 : t.accent);

const useScene = () => {
  const frame = useCurrentFrame();
  const {durationInFrames, fps} = useSceneConfig();
  const push = interpolate(frame, [0, durationInFrames], [1, 1.04], clamp);
  return {frame, dur: durationInFrames, fps, push};
};

const Caption: React.FC<{text?: string; t: Theme; delay?: number}> = ({text, t, delay = 8}) => {
  const p = usePop(delay, 120);
  if (!text) return null;
  return (
    <div style={{position: 'absolute', left: 0, right: 0, bottom: 120, display: 'flex', justifyContent: 'center'}}>
      <div style={{background: t.accent, color: t.bg, fontSize: 56, fontWeight: 900, padding: '18px 44px', borderRadius: 999,
                   transform: `scale(${p})`, boxShadow: '0 16px 40px rgba(0,0,0,0.35)', letterSpacing: -0.5}}>{text}</div>
    </div>
  );
};

// Items appear one after another over the first ~45% of the scene, in time with the narration.
const stagger = (i: number, n: number, dur: number) => 8 + Math.round((i * Math.max(12, dur * 0.45)) / Math.max(1, n));

// ---------------------------------------------------------------- explain
export const Explain: React.FC<{v: any; t: Theme}> = ({v, t}) => {
  const host = useContext(HostContext);
  const {dur, push} = useScene();
  const items = (v.items || []).slice(0, 3);
  const slide = usePop(0, 90);
  return (
    <AbsoluteFill style={{transform: `scale(${push})`}}>
      <div style={{position: 'absolute', left: 120 - (1 - slide) * 400, bottom: 40}}>
        <Character pose={v.pose || 'point'} seed={host} shirt={t.accent} height={820} />
      </div>
      <div style={{position: 'absolute', left: 700, right: 80, top: 0, bottom: 0, display: 'flex',
                   alignItems: 'center', justifyContent: 'space-evenly'}}>
        {items.map((it: any, i: number) => (
          <Badge key={i} name={it.icon} label={it.label} t={t} size={items.length > 2 ? 230 : 270}
                 delay={stagger(i, items.length, dur)} color={colorAt(t, i)} seed={i}
                 style={{marginTop: i % 2 ? 120 : -120}} />
        ))}
      </div>
    </AbsoluteFill>
  );
};

// ---------------------------------------------------------------- flow
export const Flow: React.FC<{v: any; t: Theme}> = ({v, t}) => {
  const {frame, dur, push} = useScene();
  const steps = (v.steps || []).slice(0, 5);
  const n = steps.length;
  const xs = steps.map((_: any, i: number) => 260 + (i * 1400) / Math.max(1, n - 1));
  const y = 500;
  const size = n > 4 ? 170 : 210;
  const appear = (i: number) => stagger(i, n, dur);
  const active = Math.floor(((frame - appear(n - 1)) / 24) % Math.max(1, n));
  return (
    <AbsoluteFill style={{transform: `scale(${push})`}}>
      <svg width={1920} height={1080} style={{position: 'absolute'}}>
        {xs.slice(1).map((x: number, i: number) => {
          const x0 = xs[i] + size / 2 + 10, x1 = x - size / 2 - 22;
          const p = interpolate(frame, [appear(i + 1) - 6, appear(i + 1) + 8], [0, 1], clamp);
          return (
            <g key={i}>
              <line x1={x0} y1={y} x2={x0 + (x1 - x0) * p} y2={y} stroke={t.muted} strokeWidth={8} strokeDasharray="4 18" strokeLinecap="round" />
              {p > 0.95 ? <path d={`M${x1} ${y - 20} L${x1 + 26} ${y} L${x1} ${y + 20} Z`} fill={t.accent} /> : null}
            </g>
          );
        })}
      </svg>
      {/* travelling particles */}
      {xs.slice(1).map((x: number, i: number) => {
        const start = appear(i + 1) + 10;
        if (frame < start) return null;
        const x0 = xs[i] + size / 2, x1 = x - size / 2;
        return [0, 1].map((k) => {
          const q = (((frame - start) / 34 + k * 0.5) % 1);
          return (
            <div key={`${i}-${k}`} style={{position: 'absolute', left: x0 + (x1 - x0) * q - 26, top: y - 26 - Math.sin(q * Math.PI) * 40,
                                           opacity: Math.sin(q * Math.PI)}}>
              <Icon name={v.particle || 'sparkles'} size={52} color={t.accent2} stroke={2.4} />
            </div>
          );
        });
      })}
      {steps.map((s: any, i: number) => (
        <div key={i} style={{position: 'absolute', left: xs[i] - size * 0.8, top: y - size / 2}}>
          <Badge name={s.icon} label={s.label} t={t} size={size} delay={appear(i)} color={colorAt(t, i)} seed={i}
                 emphasis={frame > appear(n - 1) + 10 && i === active ? 1.12 : 1} />
        </div>
      ))}
    </AbsoluteFill>
  );
};

// ---------------------------------------------------------------- count
export const Count: React.FC<{v: any; t: Theme}> = ({v, t}) => {
  const {frame, dur, fps, push} = useScene();
  const from = Math.max(0, Number(v.from ?? 1)), to = Math.max(1, Number(v.to ?? 5));
  const shownMax = Math.min(to, 40);
  const grow = interpolate(frame, [10, Math.max(20, dur * 0.65)], [0, 1], clamp);
  const value = Math.round(from + (to - from) * grow);
  const shown = Math.min(shownMax, Math.round(Math.min(from, shownMax) + (shownMax - Math.min(from, shownMax)) * grow));
  const cols = shownMax <= 5 ? shownMax : shownMax <= 12 ? 6 : shownMax <= 24 ? 8 : 10;
  const size = shownMax <= 5 ? 190 : shownMax <= 12 ? 130 : 90;
  const end = Math.round(Math.max(20, dur * 0.65));
  const bump = interpolate(frame, [end, end + 6, end + 16], [1, 1.14, 1], clamp);
  return (
    <AbsoluteFill style={{transform: `scale(${push})`, alignItems: 'center', justifyContent: 'center', gap: 40}}>
      <div style={{display: 'grid', gridTemplateColumns: `repeat(${cols}, ${size}px)`, gap: size * 0.22}}>
        {Array.from({length: shownMax}).map((_, i) => {
          const on = i < Math.max(1, shown);
          const appearAt = 10 + (i / Math.max(1, shownMax)) * Math.max(10, dur * 0.65);
          const pp = spring({frame: frame - appearAt, fps, config: {damping: 10}});
          return (
            <div key={i} style={{width: size, height: size, display: 'flex', alignItems: 'center', justifyContent: 'center',
                                 transform: `scale(${on ? pp : 0}) translateY(${Math.sin(frame / 15 + i) * 4}px)`}}>
              <Icon name={v.icon} size={size * 0.9} color={colorAt(t, i)} />
            </div>
          );
        })}
      </div>
      <div style={{display: 'flex', alignItems: 'baseline', gap: 30}}>
        <div style={{fontSize: 170, fontWeight: 900, color: t.accent, letterSpacing: -4, transform: `scale(${bump})`}}>
          {value}{to > shownMax && grow >= 1 ? '+' : ''}
        </div>
        {v.label ? <div style={{fontSize: 60, fontWeight: 800, color: t.text}}>{v.label}</div> : null}
      </div>
    </AbsoluteFill>
  );
};

// ---------------------------------------------------------------- versus
export const Versus: React.FC<{v: any; t: Theme}> = ({v, t}) => {
  const {frame, dur, push} = useScene();
  const decide = interpolate(frame, [dur * 0.45, dur * 0.45 + 18], [0, 1], clamp);
  const win = v.winner;
  const grow = (side: string) => (win === side ? 1 + 0.22 * decide : win && win !== 'none' ? 1 - 0.12 * decide : 1);
  const dim = (side: string) => (win && win !== 'none' && win !== side ? 1 - 0.5 * decide : 1);
  const vs = usePop(10);
  const left = v.left || {}, right = v.right || {};
  return (
    <AbsoluteFill style={{transform: `scale(${push})`}}>
      <div style={{position: 'absolute', left: 0, top: 0, bottom: 0, width: '50%', background: `${t.accent}14`,
                   clipPath: `inset(0 ${(1 - usePop(0, 80)) * 100}% 0 0)`}} />
      <div style={{position: 'absolute', right: 0, top: 0, bottom: 0, width: '50%', background: `${t.accent2}14`,
                   clipPath: `inset(0 0 0 ${(1 - usePop(4, 80)) * 100}%)`}} />
      <AbsoluteFill style={{flexDirection: 'row', alignItems: 'center', justifyContent: 'space-around', padding: '0 120px'}}>
        <Badge name={left.icon} label={left.label} t={t} size={300} delay={4} color={t.accent} emphasis={grow('left')} dim={dim('left')} seed={1} />
        <div style={{fontSize: 120, fontWeight: 900, color: t.text, transform: `scale(${vs}) rotate(${Math.sin(frame / 10) * 4}deg)`,
                     textShadow: `0 0 40px ${t.accent2}`}}>VS</div>
        <Badge name={right.icon} label={right.label} t={t} size={300} delay={12} color={t.accent2} emphasis={grow('right')} dim={dim('right')} seed={2} />
      </AbsoluteFill>
      {win && win !== 'none' ? (
        <div style={{position: 'absolute', top: 170, left: win === 'left' ? '25%' : '75%', transform: `translateX(-50%) scale(${decide})`}}>
          <Icon name="trophy" size={110} color="#ffd166" stroke={2.2} />
        </div>
      ) : null}
    </AbsoluteFill>
  );
};

// ---------------------------------------------------------------- meter
export const Meter: React.FC<{v: any; t: Theme}> = ({v, t}) => {
  const {frame, fps, push} = useScene();
  const target = Math.max(0, Math.min(100, Number(v.value) || 0));
  const sweep = spring({frame: frame - 10, fps, config: {damping: 14, stiffness: 40}});
  const val = target * sweep;
  const r = 380, cx = 960, cy = 700;
  const ang = Math.PI * (1 - val / 100);
  const arc = (from: number, to: number) => {
    const a0 = Math.PI * (1 - from / 100), a1 = Math.PI * (1 - to / 100);
    return `M${cx + r * Math.cos(a0)} ${cy - r * Math.sin(a0)} A${r} ${r} 0 0 1 ${cx + r * Math.cos(a1)} ${cy - r * Math.sin(a1)}`;
  };
  const jitter = sweep > 0.98 ? Math.sin(frame / 3) * 0.6 : 0;
  const na = ang + (jitter * Math.PI) / 180;
  return (
    <AbsoluteFill style={{transform: `scale(${push})`}}>
      <svg width={1920} height={1080} style={{position: 'absolute'}}>
        <defs>
          <linearGradient id="meterGrad" x1="0" x2="1">
            <stop offset="0" stopColor="#3ddc97" /><stop offset="0.55" stopColor="#ffd166" /><stop offset="1" stopColor="#ef476f" />
          </linearGradient>
        </defs>
        <path d={arc(0, 100)} stroke={t.panel} strokeWidth={70} fill="none" strokeLinecap="round" />
        {val > 0.5 ? <path d={arc(0, val)} stroke="url(#meterGrad)" strokeWidth={70} fill="none" strokeLinecap="round" /> : null}
        {Array.from({length: 11}).map((_, i) => {
          const a = Math.PI * (1 - i / 10);
          return <line key={i} x1={cx + (r - 60) * Math.cos(a)} y1={cy - (r - 60) * Math.sin(a)} x2={cx + (r - 90) * Math.cos(a)}
                       y2={cy - (r - 90) * Math.sin(a)} stroke={t.muted} strokeWidth={6} strokeLinecap="round" />;
        })}
        <line x1={cx} y1={cy} x2={cx + (r - 110) * Math.cos(na)} y2={cy - (r - 110) * Math.sin(na)} stroke={t.text} strokeWidth={16} strokeLinecap="round" />
        <circle cx={cx} cy={cy} r={34} fill={t.accent} />
      </svg>
      <div style={{position: 'absolute', top: 770, left: 0, right: 0, textAlign: 'center'}}>
        <div style={{fontSize: 120, fontWeight: 900, color: t.text, lineHeight: 1}}>{Math.round(val)}%</div>
        <div style={{fontSize: 52, fontWeight: 800, color: t.muted, marginTop: 10}}>{v.label}</div>
      </div>
    </AbsoluteFill>
  );
};

// ---------------------------------------------------------------- orbit
export const Orbit: React.FC<{v: any; t: Theme}> = ({v, t}) => {
  const {frame, dur, push} = useScene();
  const sats = (v.satellites || []).slice(0, 6);
  const c = v.center || {};
  const cx = 960, cy = 540, rx = 600, ry = 330;
  const turn = frame / 260;
  const pos = (i: number) => {
    const a = (i / sats.length) * Math.PI * 2 - Math.PI / 2 + turn;
    return [cx + Math.cos(a) * rx, cy + Math.sin(a) * ry];
  };
  return (
    <AbsoluteFill style={{transform: `scale(${push})`}}>
      <svg width={1920} height={1080} style={{position: 'absolute'}}>
        <ellipse cx={cx} cy={cy} rx={rx} ry={ry} stroke={t.panel} strokeWidth={4} fill="none" strokeDasharray="6 16" />
        {sats.map((_: any, i: number) => {
          const [x, y] = pos(i);
          const p = interpolate(frame, [stagger(i, sats.length, dur), stagger(i, sats.length, dur) + 12], [0, 1], clamp);
          return <line key={i} x1={cx} y1={cy} x2={cx + (x - cx) * p} y2={cy + (y - cy) * p} stroke={colorAt(t, i)} strokeOpacity={0.5} strokeWidth={5} />;
        })}
      </svg>
      <div style={{position: 'absolute', left: cx - 256, top: cy - 170}}>
        <Badge name={c.icon} label={c.label} t={t} size={320} color={t.accent} />
      </div>
      {sats.map((s: any, i: number) => {
        const [x, y] = pos(i);
        return (
          <div key={i} style={{position: 'absolute', left: x - 144, top: y - 90}}>
            <Badge name={s.icon} label={s.label} t={t} size={180} delay={stagger(i, sats.length, dur)} color={colorAt(t, i + 1)} seed={i} />
          </div>
        );
      })}
    </AbsoluteFill>
  );
};

// ---------------------------------------------------------------- character
export const CharacterScene: React.FC<{v: any; t: Theme}> = ({v, t}) => {
  const host = useContext(HostContext);
  const {dur, push} = useScene();
  const props: string[] = (v.props || []).slice(0, 3);
  const spots = [[1180, 230], [1500, 420], [1240, 600]];
  const walkIn = usePop(0, 70);
  return (
    <AbsoluteFill style={{transform: `scale(${push})`}}>
      <div style={{position: 'absolute', left: 380 - (1 - walkIn) * 500, bottom: 30}}>
        <Character pose={v.pose || 'talk'} seed={host} shirt={t.accent} height={860} />
      </div>
      {v.pose === 'think' ? <div style={{position: 'absolute', left: 860, top: 120}}><ThoughtDots color={t.muted} /></div> : null}
      {props.map((name, i) => (
        <div key={i} style={{position: 'absolute', left: spots[i][0], top: spots[i][1]}}>
          <Badge name={name} t={t} size={i === 0 ? 240 : 180} delay={stagger(i, props.length, dur)} color={colorAt(t, i)} seed={i + 3} />
        </div>
      ))}
      <Caption text={v.caption} t={t} delay={14} />
    </AbsoluteFill>
  );
};

export const MOTION_VIEWS: Record<string, React.FC<{v: any; t: Theme}>> = {
  explain: Explain, flow: Flow, count: Count, versus: Versus, meter: Meter, orbit: Orbit, character: CharacterScene,
};

