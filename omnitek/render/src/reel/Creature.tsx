import React from 'react';
import {arm, hands, Prop} from './Robot';
import {Thing} from './heroes';
import {CartoonFace} from './Animal';

// A living object: any of the stage's things (a chip, a padlock, a server, a coin...) with googly eyes, a mouth,
// noodle arms with gloves and little legs, so the subject itself can complain, panic or show off. It acts like the
// other characters (robot poses, moods, props, looking at the action). The look's "limbs" colour and "eyes" style
// come from video/stage.py. Same 360x560 box as the robot (viewBox -40 -40 440 620), facing right.

type P = [number, number];
export type CreatureLook = {limbs?: string; eyes?: string};
const INK: Record<string, string> = {dark: '#1a1d28', white: '#f4f6fa', gold: '#ffd166'};

export const Creature: React.FC<{icon: string; look?: CreatureLook; color: string; height: number; f: number; pose?: string;
                                  mood?: string; lookAt?: [number, number]; prop?: string | null; act?: number}> =
  ({icon, look = {}, color, height, f, pose = 'talk', mood = 'calm', lookAt = [0, 0], prop = null, act = 999}) => {
  const k = height / 620;
  const ink = INK[look.limbs || 'dark'] || INK.dark;
  const h = hands(pose, f, act);
  const bounce = (h.hop || 0) + (mood === 'tired' ? 0 : Math.abs(Math.sin(f / 15)) * 6);
  const squash = 1 + Math.sin(f / 15) * 0.015;
  const sR: P = [300, 290], sL: P = [60, 290];
  const [eR, hR] = arm(sR, h.r, 84, 84, 1);
  const [eL, hL] = arm(sL, h.l, 84, 84, -1);
  const lx = Math.max(-1, Math.min(1, lookAt[0]));
  const step = pose === 'walk' ? Math.sin(f / 6) * 26 : 0;
  const limb = (a: P, b: P, c: P) => (
    <g><path d={`M${a[0]} ${a[1]} Q${b[0]} ${b[1]} ${c[0]} ${c[1]}`} stroke={ink} strokeWidth={11} fill="none" strokeLinecap="round" />
      <circle cx={c[0]} cy={c[1]} r={19} fill="#ffffff" stroke={ink === INK.white ? '#9aa6c7' : ink} strokeWidth={4} /></g>
  );
  const box = {position: 'absolute' as const, left: 0, top: 0, overflow: 'visible' as const};
  return (
    <div style={{position: 'relative', width: 440 * k, height: 620 * k}}>
      <svg viewBox="-40 -40 440 620" width={440 * k} height={620 * k} style={box}>
        <ellipse cx={180} cy={548} rx={100 - bounce} ry={13} fill="rgba(0,0,0,0.3)" />
      </svg>
      <div style={{position: 'absolute', inset: 0, transform: `translateY(${-bounce * k}px) rotate(${(h.lean || 0) * 0.6}deg)`, transformOrigin: '50% 90%'}}>
        <svg viewBox="-40 -40 440 620" width={440 * k} height={620 * k} style={box}>
          {/* legs and the back arm, behind the body */}
          <path d={`M140 380 Q${132 + step} 460 ${128 + step} 520`} stroke={ink} strokeWidth={12} fill="none" strokeLinecap="round" />
          <path d={`M220 380 Q${228 - step} 460 ${232 - step} 520`} stroke={ink} strokeWidth={12} fill="none" strokeLinecap="round" />
          <ellipse cx={120 + step} cy={526} rx={30} ry={14} fill="#1b2130" /><ellipse cx={240 - step} cy={526} rx={30} ry={14} fill="#1b2130" />
          {limb(sL, eL, hL)}
        </svg>
        <div style={{position: 'absolute', left: 90 * k, top: 170 * k, transform: `scale(${squash}) rotate(${(h.tilt || 0) * 0.5 + lx * 3}deg)`}}>
          <Thing icon={icon} color={color} size={260 * k} f={f} />
        </div>
        <svg viewBox="-40 -40 440 620" width={440 * k} height={620 * k} style={box}>
          <CartoonFace mood={mood} f={f} lx={lx} eyes={[[136, 166], [222, 166]]} mouth={[182, 322]} size={1.15}
                       googly={look.eyes !== 'dots'} />
          {limb(sR, eR, hR)}
          {prop ? <Prop kind={prop} at={hR} f={f} turn={h.propTurn} /> : null}
        </svg>
      </div>
    </div>
  );
};
