import React from 'react';
import {AbsoluteFill} from 'remotion';
import {resolveTheme} from './theme';

// The picture check's sheet (video/objects.py review): each newly drawn object in a numbered cell, on the stage's
// own dark backdrop, at the size it will appear on screen, so Gemini judges what a viewer will actually see.
export const ObjectSheet: React.FC<any> = (props) => {
  const t = resolveTheme({});
  const objects: Record<string, string> = props.objects || {};
  const names: string[] = props.names || Object.keys(objects);
  return (
    <AbsoluteFill style={{background: `radial-gradient(ellipse at 50% 40%, ${t.haze}, ${t.bg} 80%)`, fontFamily: t.font}}>
      <div style={{display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', padding: 30, gap: 30}}>
        {names.map((n, i) => (
          <div key={n} style={{position: 'relative', height: 420, display: 'flex', alignItems: 'center', justifyContent: 'center',
                               borderRadius: 24, background: 'rgba(255,255,255,0.04)'}}>
            <div style={{position: 'absolute', left: 16, top: 10, color: '#ffffff', fontSize: 44, fontWeight: 900}}>{i + 1}</div>
            <div style={{width: 340, height: 340}}
                 dangerouslySetInnerHTML={{__html: (objects[n] || '').replace('<svg ', '<svg width="100%" height="100%" ')}} />
          </div>
        ))}
      </div>
    </AbsoluteFill>
  );
};
