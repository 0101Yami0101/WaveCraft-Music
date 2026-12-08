import React from 'react';
import {AbsoluteFill} from 'remotion';
import {resolveTheme} from './theme';
import {withParts} from './reel/heroes';

// The picture check's sheet (video/objects.py review): each newly drawn object in a numbered cell, on the stage's
// own dark backdrop, at the size it will appear on screen, so Gemini judges what a viewer will actually see.
// A drawing with moving parts (wheels, lids, doors) also gets a small copy in its cell's corner with those parts
// moved (wheels turned, lids and doors open), so a part that would swing off or move wrongly is caught before any
// video uses it (owner, 2026-12-08).
const MOVED = {open: 1, turn: 75};

export const ObjectSheet: React.FC<any> = (props) => {
  const t = resolveTheme({});
  const objects: Record<string, string> = props.objects || {};
  const names: string[] = props.names || Object.keys(objects);
  const wide = Boolean(props.wide);                    // scenes: 2 big 16:9 cells a row
  const sized = (svg: string) => svg.replace('<svg ', '<svg width="100%" height="100%" ');
  return (
    <AbsoluteFill style={{background: `radial-gradient(ellipse at 50% 40%, ${t.haze}, ${t.bg} 80%)`, fontFamily: t.font}}>
      <div style={{display: 'grid', gridTemplateColumns: wide ? 'repeat(2, 1fr)' : 'repeat(4, 1fr)', padding: 30, gap: 30}}>
        {names.map((n, i) => {
          const svg = objects[n] || '';
          const moves = !wide && /data-(spin|hinge)=/.test(svg);
          return (
            <div key={n} style={{position: 'relative', height: wide ? 470 : 420, display: 'flex', alignItems: 'center', justifyContent: 'center',
                                 borderRadius: 24, background: 'rgba(255,255,255,0.04)'}}>
              <div style={{position: 'absolute', left: 16, top: 10, color: '#ffffff', fontSize: 44, fontWeight: 900, zIndex: 2}}>{i + 1}</div>
              {wide ? (
                // a scene: the whole place, and beside it exactly what a phone shows (the middle third, full height),
                // which is what the viewer actually sees (owner, 2026-12-08: the phone saw only a plain triangle)
                <div style={{display: 'flex', alignItems: 'center', gap: 18}}>
                  <div style={{width: 600, height: 338}} dangerouslySetInnerHTML={{__html: sized(svg)}} />
                  <div style={{position: 'relative', width: 264, height: 469, borderRadius: 18, overflow: 'hidden', border: '4px solid #ffffff'}}>
                    <div style={{width: '100%', height: '100%'}}
                         dangerouslySetInnerHTML={{__html: svg.replace('<svg ', '<svg width="100%" height="100%" preserveAspectRatio="xMidYMid slice" ')}} />
                    <div style={{position: 'absolute', left: 0, right: 0, bottom: 6, textAlign: 'center', color: '#ffffff', fontSize: 26,
                                 fontWeight: 900, textShadow: '0 2px 6px #000'}}>PHONE</div>
                  </div>
                </div>
              ) : (
                <div style={{width: 340, height: 340}} dangerouslySetInnerHTML={{__html: sized(withParts(svg, 0, 0, 0))}} />
              )}
              {moves ? (
                <div style={{position: 'absolute', right: 8, bottom: 8, width: 150, height: 150, borderRadius: 16,
                             border: '3px dashed rgba(255,255,255,0.55)', background: 'rgba(0,0,0,0.25)'}}
                     dangerouslySetInnerHTML={{__html: sized(withParts(svg, MOVED.open, 0, MOVED.turn))}} />
              ) : null}
            </div>
          );
        })}
      </div>
    </AbsoluteFill>
  );
};
