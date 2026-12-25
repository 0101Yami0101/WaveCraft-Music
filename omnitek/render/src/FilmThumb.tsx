import React from 'react';
import {AbsoluteFill, Img, staticFile} from 'remotion';
import {resolveTheme} from './theme';

// The 3D films' custom thumbnail (1080x1920), a poster, never a frame of the video (owner, 2026-12-18: "Dont make
// thumbnail from video... make the thumbnail design unique"). The same layout every time so the Shorts read as one
// series: the topic's hero object rendered alone (a cut-out, thumb_subject.png) big and glowing on a brand burst of
// light, OMNI rendered alone (thumb_mascot.png) large in the corner pointing at it, a gold arrow between them, and
// 2-4 big words up top with one in cyan. Kept clear of the bottom fifth, where YouTube lays its own buttons.
const W = 1080;

const sizeFor = (text: string) => {
  const words = text.split(/\s+/);
  const longest = Math.max(...words.map((w) => w.length), 1);
  const bySpace = text.length <= 9 ? 230 : text.length <= 14 ? 200 : text.length <= 19 ? 176 : 150;
  return Math.min(bySpace, Math.floor((W - 140) / (longest * 0.64)));
};

type Place = {x: number; y: number; scale: number};

export const FilmThumb: React.FC<any> = (props) => {
  const t = resolveTheme({});
  const text: string = String(props.text || 'OMNITEK').toUpperCase();
  const highlight: string = String(props.highlight || '').toUpperCase();
  const size = sizeFor(text);
  const ink = '#050a14';
  const outline = [-1, 0, 1].flatMap((x) => [-1, 0, 1].map((y) => `${x * 7}px ${y * 7}px 0 ${ink}`)).join(', ');
  const gold = '#ffbe3d';
  // each film's own: the burst in its mood's colour, OMNI on either side, the words at their own slant
  // (owner, 2026-12-23: thumbnails vary - poses, angles - never the same picture with a new object)
  const cyan = props.glow || t.accent;
  const flip: boolean = !!props.flip;
  const tilt: number = typeof props.tilt === 'number' ? props.tilt : -2;
  // where the hero's centre lands (cx, cy) and how big; where OMNI's cut-out sits
  const sub: Place = props.subjectAt || {x: 105, y: -307, scale: 1.15};
  const mas: Place = props.mascotAt || {x: flip ? 190 : -260, y: 330, scale: 1.0};
  const burst = props.burst || {x: 590, y: 880};
  const intake = props.intake || null;          // {x, y}: air atoms swirl into it (a hero that takes something in)
  const arrow = props.arrow === false ? null : (props.arrow || {from: [600, 1380], to: [640, 1090]});
  const bend = flip ? -160 : 160;
  const dots = Array.from({length: 26}, (_, i) => {
    const a = (i / 26) * Math.PI * 2.4 + 0.3;
    const r = 60 + (i % 7) * 26;
    return {x: Math.cos(a) * r, y: Math.sin(a) * r * 0.75, s: 10 + (i % 4) * 5, o: 0.45 + ((i * 37) % 50) / 100};
  });
  return (
    <AbsoluteFill style={{background: '#040914', fontFamily: t.font, overflow: 'hidden'}}>
      {/* the burst: deep navy, a cyan glow behind the hero, light rays fanning out from it */}
      <AbsoluteFill style={{background: `radial-gradient(circle at ${burst.x}px ${burst.y}px, ${cyan}66 0%, #0b2a52 28%, #071226 55%, #040914 80%)`}} />
      <AbsoluteFill style={{
        background: `repeating-conic-gradient(from 0deg at ${burst.x}px ${burst.y}px, ${cyan}22 0deg 6deg, transparent 6deg 18deg)`,
        WebkitMaskImage: `radial-gradient(circle at ${burst.x}px ${burst.y}px, black 0%, black 35%, transparent 75%)`,
      }} />
      {/* star dust */}
      <AbsoluteFill style={{
        backgroundImage: 'radial-gradient(circle, #ffffffcc 1.6px, transparent 2.4px), radial-gradient(circle, #9bdcff88 1.2px, transparent 2px)',
        backgroundSize: '97px 113px, 61px 71px', backgroundPosition: '13px 29px, 41px 7px', opacity: 0.55,
      }} />
      {/* the hero, glowing */}
      <Img src={staticFile('thumb_subject.png')} style={{position: 'absolute', left: sub.x, top: sub.y, width: W * sub.scale,
        filter: `drop-shadow(0 0 28px ${cyan}aa) drop-shadow(0 0 70px ${cyan}55)`}} />
      {intake ? (
        <div style={{position: 'absolute', left: intake.x, top: intake.y}}>
          {dots.map((d, i) => (
            <div key={i} style={{position: 'absolute', left: d.x + 40, top: d.y - d.s / 2, width: d.s, height: d.s, borderRadius: '50%',
                                 background: cyan, opacity: d.o, boxShadow: `0 0 18px ${cyan}`}} />
          ))}
        </div>
      ) : null}
      {/* the arrow from OMNI's hand to the hero (only when OMNI points) */}
      {arrow ? <svg width={W} height={1920} style={{position: 'absolute', left: 0, top: 0}}>
        <defs>
          <marker id="head" markerWidth="5" markerHeight="5" refX="2.5" refY="2.5" orient="auto">
            <path d="M0,0 L5,2.5 L0,5 Z" fill={gold} />
          </marker>
        </defs>
        <path d={`M ${arrow.from[0]} ${arrow.from[1]} Q ${arrow.from[0] + bend} ${(arrow.from[1] + arrow.to[1]) / 2 + 40} ${arrow.to[0]} ${arrow.to[1]}`}
              stroke={ink} strokeWidth={34} fill="none" strokeLinecap="round" />
        <path d={`M ${arrow.from[0]} ${arrow.from[1]} Q ${arrow.from[0] + bend} ${(arrow.from[1] + arrow.to[1]) / 2 + 40} ${arrow.to[0]} ${arrow.to[1]}`}
              stroke={gold} strokeWidth={20} fill="none" strokeLinecap="round" markerEnd="url(#head)" />
      </svg> : null}
      {/* OMNI, big, in front */}
      <Img src={staticFile('thumb_mascot.png')} style={{position: 'absolute', left: mas.x, top: mas.y, width: W * mas.scale,
        filter: 'drop-shadow(0 20px 40px rgba(0,0,0,0.6))'}} />
      {/* a dark fade behind the words and at the bottom (YouTube's buttons) */}
      <div style={{position: 'absolute', left: 0, right: 0, top: 0, height: 640,
                   background: 'linear-gradient(180deg, #040914f0 0%, #040914b0 55%, transparent 100%)'}} />
      <div style={{position: 'absolute', left: 0, right: 0, bottom: 0, height: 260,
                   background: 'linear-gradient(0deg, #040914dd, transparent)'}} />
      {/* the brand mark, always in the same place */}
      <div style={{position: 'absolute', top: 92, left: 0, right: 0, display: 'flex', justifyContent: 'center', alignItems: 'center', gap: 18}}>
        <Img src={staticFile('brand_mark.png')} style={{width: 78, filter: 'drop-shadow(0 4px 10px rgba(0,0,0,0.5))'}} />
        <div style={{color: t.text, fontWeight: 900, fontSize: 44, letterSpacing: 9}}>OMNITEK</div>
      </div>
      {/* the words */}
      <div style={{position: 'absolute', top: 215, left: 0, right: 0, display: 'flex', flexDirection: 'column', alignItems: 'center',
                   padding: '0 70px', transform: `rotate(${tilt}deg)`}}>
        <div style={{textAlign: 'center', fontFamily: t.display, fontWeight: 700, fontSize: size, lineHeight: 0.98,
                     letterSpacing: 1, textShadow: `${outline}, 0 18px 40px rgba(0,0,0,0.55)`}}>
          {text.split(/\s+/).map((w, i) => (
            <span key={i} style={{color: w.replace(/[?!]/g, '') === highlight ? cyan : '#ffffff'}}>{w}{' '}</span>
          ))}
        </div>
        <div style={{marginTop: 28, width: 220, height: 14, borderRadius: 7, background: gold}} />
      </div>
      {/* the frame every OmniteK Short wears */}
      <div style={{position: 'absolute', inset: 24, borderRadius: 48, border: `6px solid ${cyan}`,
                   boxShadow: `0 0 36px ${cyan}66, inset 0 0 36px ${cyan}33`}} />
    </AbsoluteFill>
  );
};

// A LONG video's thumbnail (1280x720, script/long_writer.py videos): the same poster language as the Shorts' - the
// hero cut-out glowing on its burst of light, OMNI's cut-out, the big outlined words with one in the mood's colour,
// the brand mark and the glowing frame - laid out sideways: the hero big on one half, the words and OMNI on the
// other (`flip` swaps the halves, so the long videos vary like the Shorts).
const WW = 1280;
const WH = 720;

export const FilmThumbWide: React.FC<any> = (props) => {
  const t = resolveTheme({});
  const text: string = String(props.text || 'OMNITEK').toUpperCase();
  const highlight: string = String(props.highlight || '').toUpperCase();
  const words = text.split(/\s+/);
  const longest = Math.max(...words.map((w) => w.length), 1);
  const size = Math.min(text.length <= 12 ? 150 : text.length <= 20 ? 124 : 100, Math.floor(600 / (longest * 0.62)));
  const ink = '#050a14';
  const outline = [-1, 0, 1].flatMap((x) => [-1, 0, 1].map((y) => `${x * 5}px ${y * 5}px 0 ${ink}`)).join(', ');
  const gold = '#ffbe3d';
  const cyan = props.glow || t.accent;
  const flip: boolean = !!props.flip;
  const tilt: number = typeof props.tilt === 'number' ? props.tilt : -2;
  const sub: Place = props.subjectAt || {x: flip ? -210 : 410, y: -300, scale: 0.75};
  const mas: Place | null = props.mascotAt || null;
  const burst = props.burst || {x: flip ? 330 : 950, y: 380};
  const textLeft = flip ? 640 : 56;
  return (
    <AbsoluteFill style={{background: '#040914', fontFamily: t.font, overflow: 'hidden'}}>
      <AbsoluteFill style={{background: `radial-gradient(circle at ${burst.x}px ${burst.y}px, ${cyan}66 0%, #0b2a52 26%, #071226 52%, #040914 80%)`}} />
      <AbsoluteFill style={{
        background: `repeating-conic-gradient(from 0deg at ${burst.x}px ${burst.y}px, ${cyan}22 0deg 6deg, transparent 6deg 18deg)`,
        WebkitMaskImage: `radial-gradient(circle at ${burst.x}px ${burst.y}px, black 0%, black 30%, transparent 70%)`,
      }} />
      <AbsoluteFill style={{
        backgroundImage: 'radial-gradient(circle, #ffffffcc 1.4px, transparent 2.2px), radial-gradient(circle, #9bdcff88 1.1px, transparent 1.8px)',
        backgroundSize: '83px 97px, 53px 61px', backgroundPosition: '13px 29px, 41px 7px', opacity: 0.5,
      }} />
      <Img src={staticFile('thumb_subject.png')} style={{position: 'absolute', left: sub.x, top: sub.y, width: W * sub.scale,
        filter: `drop-shadow(0 0 22px ${cyan}aa) drop-shadow(0 0 56px ${cyan}55)`}} />
      {/* a dark fade behind the words' half */}
      <div style={{position: 'absolute', top: 0, bottom: 0, width: 760, [flip ? 'right' : 'left']: 0,
                   background: `linear-gradient(${flip ? 270 : 90}deg, #040914f2 0%, #040914b8 55%, transparent 100%)`}} />
      {mas ? <Img src={staticFile('thumb_mascot.png')} style={{position: 'absolute', left: mas.x, top: mas.y, width: W * mas.scale,
        filter: 'drop-shadow(0 14px 30px rgba(0,0,0,0.6))'}} /> : null}
      <div style={{position: 'absolute', top: 40, left: textLeft, display: 'flex', alignItems: 'center', gap: 12}}>
        <Img src={staticFile('brand_mark.png')} style={{width: 52, filter: 'drop-shadow(0 3px 8px rgba(0,0,0,0.5))'}} />
        <div style={{color: t.text, fontWeight: 900, fontSize: 30, letterSpacing: 7}}>OMNITEK</div>
      </div>
      <div style={{position: 'absolute', top: 108, left: textLeft, width: 600, transform: `rotate(${tilt}deg)`,
                   transformOrigin: flip ? 'right top' : 'left top'}}>
        <div style={{fontFamily: t.display, fontWeight: 700, fontSize: size, lineHeight: 0.96, letterSpacing: 1,
                     textAlign: flip ? 'right' : 'left', textShadow: `${outline}, 0 14px 32px rgba(0,0,0,0.55)`}}>
          {words.map((w, i) => (
            <span key={i} style={{color: w.replace(/[?!]/g, '') === highlight ? cyan : '#ffffff'}}>{w}{' '}</span>
          ))}
        </div>
        <div style={{marginTop: 18, width: 170, height: 12, borderRadius: 6, background: gold,
                     marginLeft: flip ? 'auto' : 0}} />
      </div>
      <div style={{position: 'absolute', inset: 16, borderRadius: 34, border: `5px solid ${cyan}`,
                   boxShadow: `0 0 28px ${cyan}66, inset 0 0 28px ${cyan}33`}} />
    </AbsoluteFill>
  );
};
