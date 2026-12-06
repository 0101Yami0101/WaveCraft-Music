import React from 'react';
import {AbsoluteFill, Easing, interpolate, useCurrentFrame} from 'remotion';

// Scene-to-scene transitions. Each scene's Sequence runs OVERLAP frames past
// its end; the next scene starts on top of it and reveals itself with one of
// these (each scene carries its own background, so the reveal covers fully).

export const OVERLAP = 12;
const KINDS = ['slide', 'wipe', 'zoom', 'circle', 'slide-up', 'wipe'];

const hash = (s: string) => [...String(s)].reduce((a, c) => (a * 33 + c.charCodeAt(0)) >>> 0, 5);
export const transitionFor = (id: string, index: number) => (index === 0 ? 'fade' : KINDS[(hash(id) + index) % KINDS.length]);

export const Reveal: React.FC<{kind: string; children: React.ReactNode}> = ({kind, children}) => {
  const frame = useCurrentFrame();
  const p = interpolate(frame, [0, OVERLAP], [0, 1], {extrapolateRight: 'clamp', easing: Easing.bezier(0.65, 0, 0.35, 1)});
  if (p >= 1) return <AbsoluteFill>{children}</AbsoluteFill>;
  let style: React.CSSProperties = {};
  if (kind === 'slide') style = {transform: `translateX(${(1 - p) * 100}%)`, boxShadow: '-30px 0 60px rgba(0,0,0,0.5)'};
  else if (kind === 'slide-up') style = {transform: `translateY(${(1 - p) * 100}%)`};
  else if (kind === 'wipe') style = {clipPath: `inset(0 0 0 ${(1 - p) * 100}%)`};
  else if (kind === 'zoom') style = {transform: `scale(${1.25 - 0.25 * p})`, opacity: p};
  else if (kind === 'circle') style = {clipPath: `circle(${p * 120}% at 50% 50%)`};
  else style = {opacity: p};
  return <AbsoluteFill style={style}>{children}</AbsoluteFill>;
};
