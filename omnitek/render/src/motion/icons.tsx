import React from 'react';
import {icons} from 'lucide-react';
import {spring, useCurrentFrame, useVideoConfig} from 'remotion';
import {Theme} from '../theme';

// Lucide icons (MIT) by kebab-case name, as script/scenes.py lists them.
// An unknown name draws a sparkle instead of failing the render.
const pascal = (name: string) =>
  String(name || '').split('-').map((p) => (p ? p[0].toUpperCase() + p.slice(1) : '')).join('');

export const iconFor = (name: string): React.FC<any> =>
  ((icons as any)[pascal(name)] || (icons as any).Sparkles) as React.FC<any>;

export const Icon: React.FC<{name: string; size: number; color: string; stroke?: number}> = ({name, size, color, stroke}) => {
  const C = iconFor(name);
  return <C size={size} color={color} strokeWidth={stroke ?? 1.8} />;
};

// Springy pop with a little overshoot.
export const usePop = (delay = 0, stiff = 140) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  return spring({frame: frame - delay, fps, config: {damping: 11, stiffness: stiff, mass: 0.8}});
};

// Gentle float so placed icons are never frozen.
export const useBob = (seed = 0, amount = 8) => {
  const frame = useCurrentFrame();
  return Math.sin(frame / 22 + seed * 1.7) * amount;
};

// A round badge with an icon inside and an optional label under it.
export const Badge: React.FC<{
  name: string; label?: string; t: Theme; size?: number; delay?: number; color?: string;
  emphasis?: number; dim?: number; seed?: number; style?: React.CSSProperties;
}> = ({name, label, t, size = 180, delay = 0, color, emphasis = 1, dim = 1, seed = 0, style}) => {
  const p = usePop(delay);
  const bob = useBob(seed, size * 0.03);
  const c = color || t.accent;
  return (
    <div style={{display: 'flex', flexDirection: 'column', alignItems: 'center', width: size * 1.6,
                 transform: `translateY(${bob}px) scale(${Math.max(0, p) * emphasis})`, opacity: Math.min(1, p * 1.5) * dim,
                 ...style}}>
      <div style={{width: size, height: size, borderRadius: size / 2, background: t.bg2, border: `${Math.max(4, size / 28)}px solid ${c}`,
                   display: 'flex', alignItems: 'center', justifyContent: 'center',
                   boxShadow: `0 ${size / 10}px ${size / 3}px rgba(0,0,0,0.35), 0 0 ${size / 4}px ${c}44`}}>
        <Icon name={name} size={size * 0.52} color={c} />
      </div>
      {label ? (
        <div style={{marginTop: size * 0.14, fontSize: Math.max(30, size * 0.2), fontWeight: 800, textAlign: 'center',
                     lineHeight: 1.1, color: t.text, textShadow: '0 3px 12px rgba(0,0,0,0.5)'}}>{label}</div>
      ) : null}
    </div>
  );
};
