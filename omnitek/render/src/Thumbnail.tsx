import React from 'react';
import {AbsoluteFill, Img, staticFile} from 'remotion';
import {resolveTheme} from './theme';

// The YouTube thumbnail (1280x720): an illustration, a dark gradient for
// contrast, the subject in huge type and a small kicker. Big and short on
// purpose: it has to read at phone size.
export const Thumbnail: React.FC<any> = (props) => {
  const t = resolveTheme(props.theme);
  const text: string = props.text || 'OMNITEK';
  const size = text.length > 22 ? 92 : text.length > 14 ? 112 : 136;
  return (
    <AbsoluteFill style={{background: t.bg, fontFamily: t.font}}>
      {props.image ? (
        <Img src={staticFile(props.image)} style={{width: '100%', height: '100%', objectFit: 'cover'}} />
      ) : null}
      <AbsoluteFill style={{background: `linear-gradient(90deg, ${t.bg}f2 0%, ${t.bg}cc 42%, transparent 75%)`}} />
      <AbsoluteFill style={{padding: '0 70px', justifyContent: 'center'}}>
        <div style={{display: 'inline-block', alignSelf: 'flex-start', background: t.accent, color: t.bg,
                     fontWeight: 900, fontSize: 40, padding: '8px 22px', borderRadius: 10, letterSpacing: 2}}>
          {props.kicker || 'EXPLAINED'}
        </div>
        <div style={{marginTop: 26, color: '#ffffff', fontWeight: 900, fontSize: size, lineHeight: 0.98,
                     letterSpacing: -2, maxWidth: 760, textShadow: '0 6px 30px rgba(0,0,0,0.6)'}}>
          {text}
        </div>
      </AbsoluteFill>
      <div style={{position: 'absolute', right: 36, bottom: 26, color: '#ffffffcc', fontWeight: 800, fontSize: 30,
                   letterSpacing: 3}}>OMNITEK</div>
    </AbsoluteFill>
  );
};
