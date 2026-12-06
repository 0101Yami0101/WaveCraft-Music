import React from 'react';
import {AbsoluteFill} from 'remotion';
import {resolveTheme} from './theme';
import {CastMember} from './reel/Cast';
import {MoodFx} from './reel/Robot';
import {colorFor} from './reel/heroes';

// A test sheet: a grid of cast members (modal_app.py cast_test), to check every drawing at a glance.
export const CastGallery: React.FC<any> = (props) => {
  const t = resolveTheme({});
  const members: any[] = props.members || [];
  const cols = props.cols || 6;
  const H = props.cell || 420;
  return (
    <AbsoluteFill style={{background: `radial-gradient(ellipse at 50% 40%, ${t.haze}, ${t.bg} 80%)`, fontFamily: t.font}}>
      <div style={{display: 'grid', gridTemplateColumns: `repeat(${cols}, 1fr)`, padding: 30, gap: 10}}>
        {members.map((m, i) => (
          <div key={i} style={{display: 'flex', flexDirection: 'column', alignItems: 'center'}}>
            <div style={{position: 'relative', height: H, display: 'flex', alignItems: 'flex-end'}}>
              <CastMember role={m.role} look={m.costume || {}} icon={m.icon} color={colorFor(String(i), t.accent, t.accent2, i)}
                          height={H} f={m.f ?? 30} pose={m.pose} mood={m.mood} lookAt={[0.6, 0]} prop={m.prop || null} />
              <MoodFx mood={m.mood || 'calm'} f={30} x={H * 0.55} y={H * 0.02} scale={H / 560} />
            </div>
            <div style={{color: '#cfe0f5', fontSize: 20, fontWeight: 800, marginTop: 4, textAlign: 'center'}}>{m.caption || ''}</div>
          </div>
        ))}
      </div>
    </AbsoluteFill>
  );
};
