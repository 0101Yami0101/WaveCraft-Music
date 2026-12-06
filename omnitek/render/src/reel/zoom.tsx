import React from 'react';
import {Theme} from '../theme';

// The camera's zoom, for text that should stay readable when the camera pulls back:
// labels grow as the view zooms out (up to 1.7x), so on screen they never shrink below
// about 80% of their design size.
export const ZoomContext = React.createContext(1);
export const useLabelScale = () => {
  const zoom = React.useContext(ZoomContext);
  return Math.max(1, Math.min(1.7, 0.8 / Math.max(0.1, zoom)));
};

// The small caption under a group of things ("YOUR REPLY", "5 GUESSES"): spaced capitals, quiet colour.
export const SubLabel: React.FC<{text: string; t: Theme; style?: React.CSSProperties}> = ({text, t, style}) => {
  const k = useLabelScale();
  if (!text) return null;
  return (
    <div style={{fontFamily: t.font, fontSize: 30 * k, fontWeight: 900, letterSpacing: 3 * k, textTransform: 'uppercase',
                 color: t.muted, whiteSpace: 'nowrap', textShadow: '0 2px 8px rgba(0,0,0,0.6)', ...style}}>{text}</div>
  );
};
