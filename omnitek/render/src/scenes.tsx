import React from 'react';
import {AbsoluteFill, Img, OffthreadVideo, interpolate, spring, staticFile, useCurrentFrame, useVideoConfig} from 'remotion';
import {useSceneConfig} from './motion/length';
import {Theme} from './theme';
import {Icon} from './motion/icons';
import {MOTION_VIEWS} from './motion/templates';
import {LottieScene} from './motion/LottieScene';

// One component per scene type (script/scenes.py lists them). Every prop is
// treated as possibly missing, so an odd spec can't crash a render.

const useEnter = (delay = 0) => {
  const frame = useCurrentFrame();
  const {fps} = useSceneConfig();
  return spring({frame: frame - delay, fps, config: {damping: 200}, durationInFrames: 24});
};

const useExit = () => {
  const frame = useCurrentFrame();
  const {durationInFrames} = useSceneConfig();
  return interpolate(frame, [durationInFrames - 10, durationInFrames], [1, 0], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
};

// A slow push-in for the whole scene, so nothing on screen is ever completely still.
const usePush = () => {
  const frame = useCurrentFrame();
  const {durationInFrames} = useSceneConfig();
  return interpolate(frame, [0, durationInFrames], [1, 1.045], {extrapolateRight: 'clamp'});
};

const Stage: React.FC<{children: React.ReactNode}> = ({children}) => {
  const out = useExit();
  const push = usePush();
  return (
    <AbsoluteFill style={{padding: '150px 150px 110px', justifyContent: 'center', opacity: out,
                          transform: `scale(${push})`}}>
      {children}
    </AbsoluteFill>
  );
};

const Rise: React.FC<{delay?: number; children: React.ReactNode; style?: React.CSSProperties}> = ({delay = 0, children, style}) => {
  const p = useEnter(delay);
  return <div style={{opacity: p, transform: `translateY(${(1 - p) * 40}px)`, ...style}}>{children}</div>;
};

const Title: React.FC<{v: any; t: Theme}> = ({v, t}) => {
  const p = useEnter();
  return (
    <Stage>
      <div style={{transform: `scale(${0.9 + p * 0.1})`, opacity: p}}>
        <div style={{fontSize: 110, fontWeight: 800, lineHeight: 1.05, letterSpacing: -2}}>{v.text}</div>
        {v.subtitle ? <Rise delay={10}><div style={{fontSize: 44, color: t.accent, marginTop: 28}}>{v.subtitle}</div></Rise> : null}
      </div>
    </Stage>
  );
};

const Bullets: React.FC<{v: any; t: Theme}> = ({v, t}) => (
  <Stage>
    <Rise><div style={{fontSize: 64, fontWeight: 800, marginBottom: 44}}>{v.heading}</div></Rise>
    {(v.items || []).map((item: string, i: number) => (
      <Rise key={i} delay={8 + i * 10}>
        <div style={{display: 'flex', gap: 26, alignItems: 'baseline', fontSize: 44, marginBottom: 26, color: t.text}}>
          <span style={{width: 18, height: 18, borderRadius: 9, background: i % 2 ? t.accent2 : t.accent, flexShrink: 0}} />
          <span>{item}</span>
        </div>
      </Rise>
    ))}
  </Stage>
);

const Stat: React.FC<{v: any; t: Theme}> = ({v, t}) => {
  const p = useEnter();
  return (
    <Stage>
      <div style={{textAlign: 'center'}}>
        <div style={{fontSize: 230, fontWeight: 900, color: t.accent, transform: `scale(${0.6 + p * 0.4})`, opacity: p, letterSpacing: -6}}>
          {v.value}
        </div>
        <Rise delay={12}><div style={{fontSize: 52, color: t.muted}}>{v.label}</div></Rise>
      </div>
    </Stage>
  );
};

const Quote: React.FC<{v: any; t: Theme}> = ({v, t}) => (
  <Stage>
    <Rise><div style={{fontSize: 62, fontStyle: 'italic', lineHeight: 1.3, borderLeft: `10px solid ${t.accent}`, paddingLeft: 48}}>“{v.text}”</div></Rise>
    <Rise delay={14}><div style={{fontSize: 38, color: t.muted, marginTop: 30, paddingLeft: 58}}>— {v.who}</div></Rise>
  </Stage>
);

const layoutNodes = (nodes: any[], kind: string) => {
  const n = nodes.length;
  if (kind === 'layers') return nodes.map((nd, i) => ({...nd, x: 960, y: 230 + (i * 640) / Math.max(1, n - 1)}));
  if (kind === 'hub') {
    return nodes.map((nd, i) => {
      if (i === 0) return {...nd, x: 960, y: 560};
      const a = ((i - 1) / Math.max(1, n - 1)) * Math.PI * 2 - Math.PI / 2;
      return {...nd, x: 960 + Math.cos(a) * 560, y: 560 + Math.sin(a) * 300};
    });
  }
  // flow: spread across the middle of the frame, zig-zagging so labels have room
  const left = n <= 2 ? 560 : 300, right = n <= 2 ? 1360 : 1620;
  return nodes.map((nd, i) => ({...nd, x: left + (i * (right - left)) / Math.max(1, n - 1), y: 560 + (i % 2 ? 90 : -90)}));
};

const Diagram: React.FC<{v: any; t: Theme}> = ({v, t}) => {
  const frame = useCurrentFrame();
  const nodes = layoutNodes(v.nodes || [], v.kind || 'flow');
  const at = Object.fromEntries(nodes.map((n: any) => [String(n.id), n]));
  return (
    <AbsoluteFill style={{opacity: useExit(), transform: `scale(${usePush()})`}}>
      <svg width={1920} height={1080} style={{position: 'absolute', top: 0, left: 0}}>
        <defs>
          <marker id="arrow" markerWidth="12" markerHeight="12" refX="10" refY="6" orient="auto">
            <path d="M0,0 L12,6 L0,12 z" fill={t.accent} />
          </marker>
        </defs>
        {(v.edges || []).map((e: any[], i: number) => {
          const a = at[String(e[0])], b = at[String(e[1])];
          if (!a || !b) return null;
          const p = interpolate(frame, [14 + i * 8, 34 + i * 8], [0, 1], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
          const x2 = a.x + (b.x - a.x) * p, y2 = a.y + (b.y - a.y) * p;
          return (
            <g key={i}>
              <line x1={a.x} y1={a.y} x2={x2} y2={y2} stroke={t.accent} strokeWidth={5} markerEnd={p > 0.95 ? 'url(#arrow)' : undefined} />
              {e[2] ? <text x={(a.x + b.x) / 2} y={(a.y + b.y) / 2 - 18} fill={t.muted} fontSize={28} textAnchor="middle"
                            opacity={p} fontFamily={t.font}>{e[2]}</text> : null}
            </g>
          );
        })}
      </svg>
      {nodes.map((n: any, i: number) => (
        <Rise key={n.id} delay={i * 6} style={{position: 'absolute', left: n.x - 150, top: n.y - (n.icon ? 95 : 50), width: 300}}>
          <div style={{background: t.bg2, border: `3px solid ${i % 2 ? t.accent2 : t.accent}`, borderRadius: 22, padding: '24px 18px',
                       fontSize: 32, fontWeight: 700, textAlign: 'center', boxShadow: '0 10px 40px rgba(0,0,0,0.35)'}}>
            {n.icon ? <div style={{display: 'flex', justifyContent: 'center', marginBottom: 10}}>
              <Icon name={n.icon} size={64} color={i % 2 ? t.accent2 : t.accent} /></div> : null}
            {n.label}
          </div>
        </Rise>
      ))}
    </AbsoluteFill>
  );
};

const Compare: React.FC<{v: any; t: Theme}> = ({v, t}) => (
  <Stage>
    <div style={{display: 'grid', gridTemplateColumns: '1.1fr 1fr 1fr', gap: 18, fontSize: 38}}>
      <div />
      <Rise><div style={{fontWeight: 800, color: t.accent, fontSize: 48}}>{v.left_title}</div></Rise>
      <Rise delay={6}><div style={{fontWeight: 800, color: t.accent2, fontSize: 48}}>{v.right_title}</div></Rise>
      {(v.rows || []).flatMap((row: any[], i: number) =>
        [0, 1, 2].map((c) => (
          <Rise key={`${i}-${c}`} delay={12 + i * 8 + c * 3}>
            <div style={{background: t.panel, borderRadius: 14, padding: '20px 24px', color: c === 0 ? t.muted : t.text}}>
              {row?.[c] ?? ''}
            </div>
          </Rise>
        )),
      )}
    </div>
  </Stage>
);

const Timeline: React.FC<{v: any; t: Theme}> = ({v, t}) => {
  const frame = useCurrentFrame();
  const events = v.events || [];
  const line = interpolate(frame, [0, 30], [0, 100], {extrapolateRight: 'clamp'});
  return (
    <Stage>
      <div style={{position: 'relative', height: 420}}>
        <div style={{position: 'absolute', top: 200, left: 0, height: 6, width: `${line}%`, background: t.accent}} />
        {events.map((e: any, i: number) => {
          const left = (i / Math.max(1, events.length - 1)) * 92;
          return (
            <Rise key={i} delay={10 + i * 10} style={{position: 'absolute', left: `${left}%`, top: i % 2 ? 230 : 40, width: 320}}>
              <div style={{fontSize: 46, fontWeight: 800, color: t.accent}}>{e.when}</div>
              <div style={{fontSize: 32, color: t.text, marginTop: 8}}>{e.what}</div>
            </Rise>
          );
        })}
      </div>
    </Stage>
  );
};

const Chart: React.FC<{v: any; t: Theme}> = ({v, t}) => {
  const frame = useCurrentFrame();
  const values: number[] = (v.values || []).map(Number);
  const max = Math.max(...values, 1);
  return (
    <Stage>
      <div style={{display: 'flex', alignItems: 'flex-end', gap: 50, height: 600}}>
        {values.map((val, i) => {
          const grow = interpolate(frame, [8 + i * 6, 32 + i * 6], [0, 1], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
          return (
            <div key={i} style={{flex: 1, textAlign: 'center'}}>
              <div style={{fontSize: 44, fontWeight: 800, marginBottom: 14, opacity: grow}}>{val}{v.unit ? ` ${v.unit}` : ''}</div>
              <div style={{height: (val / max) * 440 * grow, background: i % 2 ? t.accent2 : t.accent, borderRadius: '14px 14px 0 0'}} />
              <div style={{fontSize: 32, color: t.muted, marginTop: 18}}>{v.labels?.[i]}</div>
            </div>
          );
        })}
      </div>
    </Stage>
  );
};

const Code: React.FC<{v: any; t: Theme}> = ({v, t}) => {
  const frame = useCurrentFrame();
  const code = String(v.code || '');
  const shown = code.slice(0, Math.floor(frame * 2.2));
  return (
    <Stage>
      <Rise>
        <div style={{background: '#0d1117', borderRadius: 24, padding: 48, border: `2px solid ${t.panel}`,
                     fontFamily: t.mono, fontSize: 38, whiteSpace: 'pre-wrap', color: '#e6edf3', minHeight: 300}}>
          <div style={{color: t.muted, fontSize: 26, marginBottom: 24}}>{v.language}</div>
          {shown}
          <span style={{opacity: frame % 30 < 15 ? 1 : 0, color: t.accent}}>▍</span>
        </div>
      </Rise>
    </Stage>
  );
};

// Stand-in for media scenes (screenshot, broll, ai_image, ai_clip) until
// Phase 4 brings real images and footage: an animated card with the idea.
const MediaCard: React.FC<{v: any; t: Theme}> = ({v, t: given}) => {
  const frame = useCurrentFrame();
  const t = given || ({accent: '#4cc9f0', accent2: '#f72585', bg2: '#141b33'} as Theme);
  const label = v.caption || v.query || v.prompt || '';
  return (
    <Stage>
      <div style={{position: 'relative', height: 640, borderRadius: 36, overflow: 'hidden',
                   background: `linear-gradient(${120 + frame * 0.4}deg, ${t.accent}55, ${t.bg2} 45%, ${t.accent2}44)`}}>
        <div style={{position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 80}}>
          <Rise><div style={{fontSize: 52, fontWeight: 700, textAlign: 'center', lineHeight: 1.25}}>{label}</div></Rise>
        </div>
      </div>
    </Stage>
  );
};

// A slow camera move over a still: direction varies per scene so a run of
// illustrations doesn't all drift the same way.
const KenBurns: React.FC<{src: string; seed: string; strong?: boolean}> = ({src, seed, strong}) => {
  const frame = useCurrentFrame();
  const {durationInFrames} = useSceneConfig();
  const k = [...seed].reduce((a, c) => a + c.charCodeAt(0), 0) % 4;
  const p = interpolate(frame, [0, durationInFrames], [0, 1], {extrapolateRight: 'clamp'});
  const zoom = (strong ? 1.06 : 1.03) + p * (strong ? 0.16 : 0.09);
  const dx = (k % 2 ? 1 : -1) * p * (strong ? 50 : 30);
  const dy = (k > 1 ? 1 : -1) * p * (strong ? 30 : 18);
  return (
    <AbsoluteFill style={{overflow: 'hidden', opacity: useExit()}}>
      <Img src={staticFile(src)} style={{width: '100%', height: '100%', objectFit: 'cover',
                                         transform: `scale(${zoom}) translate(${dx}px, ${dy}px)`}} />
      <AbsoluteFill style={{background: 'linear-gradient(180deg, rgba(0,0,0,0.35), transparent 25%, transparent 75%, rgba(0,0,0,0.45))'}} />
    </AbsoluteFill>
  );
};

const Illustration: React.FC<{v: any; t: Theme}> = ({v}) =>
  v.asset ? <KenBurns src={v.asset} seed={v.asset} strong={v.type === 'ai_clip'} /> : <MediaCard v={v} t={null as any} />;

// A source page in a browser window, scrolling slowly down it.
const Screenshot: React.FC<{v: any; t: Theme}> = ({v, t}) => {
  const frame = useCurrentFrame();
  const {durationInFrames} = useSceneConfig();
  if (!v.asset) return <MediaCard v={v} t={t} />;
  if (v.asset_kind === 'image') return <KenBurns src={v.asset} seed={v.asset} />;
  const host = (() => { try { return new URL(v.url).hostname; } catch { return ''; } })();
  const scroll = interpolate(frame, [15, durationInFrames - 10], [0, -420], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
  return (
    <Stage>
      <Rise>
        <div style={{borderRadius: 22, overflow: 'hidden', boxShadow: '0 30px 80px rgba(0,0,0,0.5)', background: '#fff'}}>
          <div style={{height: 54, background: '#1f2330', display: 'flex', alignItems: 'center', gap: 12, padding: '0 22px'}}>
            {['#ff5f57', '#febc2e', '#28c840'].map((c) => <span key={c} style={{width: 16, height: 16, borderRadius: 8, background: c}} />)}
            <span style={{marginLeft: 20, color: '#c9cfdd', fontSize: 24, fontFamily: t.mono}}>{host}</span>
          </div>
          <div style={{height: 640, overflow: 'hidden'}}>
            <Img src={staticFile(v.asset)} style={{width: '100%', transform: `translateY(${scroll}px)`}} />
          </div>
        </div>
      </Rise>
      {v.caption ? <Rise delay={10}><div style={{marginTop: 26, fontSize: 34, color: t.muted}}>{v.caption}</div></Rise> : null}
    </Stage>
  );
};

// Stock footage, slowed down if the clip is shorter than the scene.
const Broll: React.FC<{v: any; t: Theme}> = ({v, t}) => {
  const {durationInFrames, fps} = useSceneConfig();
  if (!v.asset) return <MediaCard v={v} t={t} />;
  if (v.asset_kind === 'image') return <KenBurns src={v.asset} seed={v.asset} />;
  const clip = Number(v.asset_seconds) || durationInFrames / fps;
  const rate = Math.max(0.5, Math.min(1, clip / (durationInFrames / fps)));
  return (
    <AbsoluteFill style={{opacity: useExit()}}>
      <OffthreadVideo src={staticFile(v.asset)} muted playbackRate={rate}
                      style={{width: '100%', height: '100%', objectFit: 'cover'}} />
      <AbsoluteFill style={{background: 'linear-gradient(180deg, rgba(0,0,0,0.3), transparent 30%, transparent 70%, rgba(0,0,0,0.4))'}} />
    </AbsoluteFill>
  );
};

const VIEWS: Record<string, React.FC<{v: any; t: Theme}>> = {
  title: Title, bullets: Bullets, stat: Stat, quote: Quote, diagram: Diagram, compare: Compare,
  timeline: Timeline, chart: Chart, code: Code,
  screenshot: Screenshot, broll: Broll, ai_image: Illustration, ai_clip: Illustration,
  lottie: LottieScene, ...MOTION_VIEWS,
};

export const SceneView: React.FC<{scene: any; theme: Theme}> = ({scene, theme}) => {
  const visual = scene.visual || {type: 'character', pose: 'talk'};
  const View = VIEWS[visual.type] || MOTION_VIEWS.character;
  return <View v={visual} t={theme} />;
};
