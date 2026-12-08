import React from 'react';
import {AbsoluteFill, Img, staticFile} from 'remotion';
import {resolveTheme} from './theme';
import {MoodFx} from './reel/Robot';
import {CastMember} from './reel/Cast';
import {ObjectsContext, Thing} from './reel/heroes';

// A Short's custom thumbnail (1080x1920). The SAME layout and brand colours every time, so the channel's
// Shorts read as one series (owner, 2026-12-05); only what says the topic changes (script/thumbs.py):
// 2-4 big words with one in cyan, one big icon, and the episode's lead character reacting to it (video/stage.py
// lead_character: the same person, robot, animal or living object the video stars). No characters in the story:
// the icon itself comes alive (a creature) instead.
// Kept clear of the bottom fifth, where YouTube lays its own title and buttons over a Short.
const W = 1080;
const ROBOT_H = 880;
const ICON = 500;
const HERO_W = 980;
const ROBOT_W = (ROBOT_H * 440) / 620;          // Robot's viewBox is 440x620

const sizeFor = (text: string) => {
  const words = text.split(/\s+/);
  const longest = Math.max(...words.map((w) => w.length), 1);
  const bySpace = text.length <= 9 ? 230 : text.length <= 14 ? 196 : text.length <= 19 ? 168 : 148;
  return Math.min(bySpace, Math.floor((W - 140) / (longest * 0.64)));   // the longest word must fit one line
};

export const ShortThumb: React.FC<any> = (props) => {
  const t = resolveTheme({});                  // always the brand colours, never the episode's rolled theme
  const text: string = String(props.text || 'OMNITEK').toUpperCase();
  const highlight: string = String(props.highlight || '').toUpperCase();
  const size = sizeFor(text);
  const ink = '#050a14';
  const outline = [-1, 0, 1].flatMap((x) => [-1, 0, 1].map((y) => `${x * 7}px ${y * 7}px 0 ${ink}`)).join(', ');
  const f = 30;
  const lead = props.lead || null;
  const solo = !lead || lead.role === 'creature';
  const mood = props.mood || 'shocked';
  const gold = '#ffbe3d';
  return (
    <ObjectsContext.Provider value={props.objects || {}}>
    <AbsoluteFill style={{background: `linear-gradient(180deg, #0d1d38 0%, ${t.bg} 72%)`, fontFamily: t.font, overflow: 'hidden'}}>
      {/* backdrop: steel-blue haze and a faint circuit grid fading out from the middle */}
      <AbsoluteFill style={{background: `radial-gradient(ellipse 70% 45% at 50% 62%, ${t.haze}88, transparent 75%)`}} />
      <AbsoluteFill style={{
        backgroundImage: `linear-gradient(${t.accent}14 2px, transparent 2px), linear-gradient(90deg, ${t.accent}14 2px, transparent 2px)`,
        backgroundSize: '90px 90px',
        WebkitMaskImage: 'radial-gradient(ellipse 80% 60% at 50% 55%, black 30%, transparent 80%)',
      }} />
      <div style={{position: 'absolute', left: 0, right: 0, top: 1600, height: 320,
                   background: `linear-gradient(180deg, transparent, ${t.bg}ee 50%)`}} />
      {/* the brand mark, always in the same place */}
      <div style={{position: 'absolute', top: 92, left: 0, right: 0, display: 'flex', justifyContent: 'center', alignItems: 'center', gap: 18}}>
        <Img src={staticFile('brand_mark.png')} style={{width: 78, filter: 'drop-shadow(0 4px 10px rgba(0,0,0,0.5))'}} />
        <div style={{color: t.text, fontWeight: 900, fontSize: 44, letterSpacing: 9}}>OMNITEK</div>
      </div>
      {/* the words, then the picture filling the space under them (1 or 3 lines of words, never a gap) */}
      <div style={{position: 'absolute', top: 230, bottom: 130, left: 0, right: 0, display: 'flex', flexDirection: 'column',
                   alignItems: 'center'}}>
        <div style={{display: 'flex', flexDirection: 'column', alignItems: 'center', padding: '0 70px', transform: 'rotate(-2deg)'}}>
          <div style={{textAlign: 'center', fontFamily: t.display, fontWeight: 700, fontSize: size, lineHeight: 0.98,
                       letterSpacing: 1, textShadow: `${outline}, 0 18px 40px rgba(0,0,0,0.55)`}}>
            {text.split(/\s+/).map((w, i) => (
              <span key={i} style={{color: w.replace(/[?!]/g, '') === highlight ? t.accent : '#ffffff'}}>{w}{' '}</span>
            ))}
          </div>
          <div style={{marginTop: 28, width: 220, height: 14, borderRadius: 7, background: gold}} />
        </div>
        <div style={{flex: 1, width: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center'}}>
          {/* the hero: a warm glow, the topic's icon, and the robot reacting to it */}
          {solo ? (
            <div style={{position: 'relative', width: ROBOT_W * 1.15, height: ROBOT_H * 1.15}}>
              <div style={{position: 'absolute', left: -120, top: -40, width: 900, height: 900, borderRadius: '50%',
                           background: `radial-gradient(circle, ${gold}44, transparent 65%)`}} />
              <CastMember role="creature" icon={(lead && lead.icon) || props.icon || 'sparkles'} look={(lead && lead.costume) || {}} color={gold}
                          height={ROBOT_H * 1.15} f={f} pose={props.pose || 'point'} mood={mood} lookAt={[0.4, -0.2]} />
              <MoodFx mood={mood} f={f} x={ROBOT_H * 0.7} y={0} scale={ROBOT_H / 500} />
            </div>
          ) : (
          <div style={{position: 'relative', width: HERO_W, height: ROBOT_H}}>
            <div style={{position: 'absolute', left: 300, top: -60, width: 760, height: 760, borderRadius: '50%',
                         background: `radial-gradient(circle, ${gold}55, transparent 65%)`}} />
            <div style={{position: 'absolute', left: 450, top: 90, transform: 'rotate(6deg)'}}>
              <Thing icon={props.icon || 'sparkles'} color={gold} size={ICON} f={f} />
            </div>
            <div style={{position: 'absolute', left: 0, top: 0, width: ROBOT_W, height: ROBOT_H}}>
              <CastMember role={lead.role} look={lead.costume || {}} icon={lead.icon} color={t.accent} height={ROBOT_H} f={f}
                          pose={props.pose || 'point'} mood={mood} lookAt={[1, -0.2]} />
              <MoodFx mood={mood} f={f} x={ROBOT_H * 0.55} y={ROBOT_H * 0.02} scale={ROBOT_H / 560} />
            </div>
          </div>
          )}
        </div>
      </div>
      {/* the frame every OmniteK Short wears */}
      <div style={{position: 'absolute', inset: 24, borderRadius: 48, border: `6px solid ${t.accent}`,
                   boxShadow: `0 0 36px ${t.accent}66, inset 0 0 36px ${t.accent}33`}} />
    </AbsoluteFill>
    </ObjectsContext.Provider>
  );
};
