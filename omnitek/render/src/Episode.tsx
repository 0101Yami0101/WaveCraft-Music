import React from 'react';
import {AbsoluteFill, Audio, Sequence, interpolate, staticFile, useCurrentFrame, useVideoConfig} from 'remotion';
import {resolveTheme, Theme} from './theme';
import {SceneView} from './scenes';
import {HostContext} from './motion/templates';
import {SceneLength} from './motion/length';
import {OVERLAP, Reveal, transitionFor} from './motion/transitions';

// Drawn inside every scene (offset = the scene's start), so a transition
// reveals a whole new frame and the drift stays continuous across scenes.
const Background: React.FC<{theme: Theme; offset?: number}> = ({theme, offset = 0}) => {
  const frame = useCurrentFrame() + offset;
  const drift = (frame / 30) * 6;
  const motif =
    theme.motif === 'dots'
      ? `radial-gradient(${theme.panel} 2px, transparent 2px)`
      : theme.motif === 'lines'
      ? `repeating-linear-gradient(135deg, ${theme.panel} 0 2px, transparent 2px 46px)`
      : `linear-gradient(${theme.panel} 1px, transparent 1px), linear-gradient(90deg, ${theme.panel} 1px, transparent 1px)`;
  return (
    <AbsoluteFill style={{background: `radial-gradient(circle at 20% 20%, ${theme.bg2}, ${theme.bg} 65%)`}}>
      <AbsoluteFill
        style={{
          backgroundImage: motif,
          backgroundSize: theme.motif === 'dots' ? '38px 38px' : '64px 64px',
          backgroundPosition: `${drift}px ${drift}px`,
          opacity: 0.55,
        }}
      />
      <AbsoluteFill
        style={{
          background: `radial-gradient(circle at ${70 + Math.sin(frame / 90) * 10}% ${60 + Math.cos(frame / 110) * 10}%, ${theme.accent}22, transparent 45%)`,
        }}
      />
    </AbsoluteFill>
  );
};

const Chrome: React.FC<{theme: Theme; chapters: any[]; title: string}> = ({theme, chapters, title}) => {
  const frame = useCurrentFrame();
  const {fps, durationInFrames} = useVideoConfig();
  const now = frame / fps;
  const current = [...(chapters || [])].reverse().find((c) => now >= c.start);
  return (
    <AbsoluteFill style={{pointerEvents: 'none'}}>
      <div style={{position: 'absolute', top: 44, left: 60, display: 'flex', gap: 16, alignItems: 'center',
                   fontFamily: theme.font, color: theme.muted, fontSize: 26, letterSpacing: 1}}>
        <span style={{color: theme.accent, fontWeight: 800}}>OMNITEK</span>
        {current ? <span style={{opacity: 0.9}}>· {current.title}</span> : null}
      </div>
      <div style={{position: 'absolute', left: 0, bottom: 0, height: 6, background: theme.panel, width: '100%'}} />
      <div style={{position: 'absolute', left: 0, bottom: 0, height: 6, background: theme.accent,
                   width: `${interpolate(frame, [0, durationInFrames], [0, 100], {extrapolateRight: 'clamp'})}%`}} />
    </AbsoluteFill>
  );
};

export const Episode: React.FC<any> = (props) => {
  const theme = resolveTheme(props.theme);
  return (
    <AbsoluteFill style={{fontFamily: theme.font, color: theme.text}}>
      <Background theme={theme} />
      <HostContext.Provider value={String(props.title || 'omnitek')}>
        {(props.scenes || []).map((s: any, i: number, all: any[]) => {
          const frames = s.frames + (i < all.length - 1 ? OVERLAP : 0);
          return (
            <Sequence key={s.id} from={s.start_frame} durationInFrames={frames} layout="none">
              <SceneLength.Provider value={frames}>
                <Reveal kind={transitionFor(String(s.id), i)}>
                  <Background theme={theme} offset={s.start_frame} />
                  <SceneView scene={s} theme={theme} />
                </Reveal>
              </SceneLength.Provider>
            </Sequence>
          );
        })}
      </HostContext.Provider>
      <Chrome theme={theme} chapters={props.chapters} title={props.title} />
      {props.audio ? <Audio src={staticFile(props.audio)} /> : null}
    </AbsoluteFill>
  );
};
