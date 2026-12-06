import React, {useEffect, useState} from 'react';
import {Lottie} from '@remotion/lottie';
import {AbsoluteFill, cancelRender, continueRender, delayRender, staticFile} from 'remotion';
import {Theme} from '../theme';

// A Lottie animation, played from a file that intake/lottie.py has already
// cleaned (no expressions, no image or font URLs). Only local files are
// loaded, from the render's own public folder.
export const LottieScene: React.FC<{v: any; t: Theme}> = ({v, t}) => {
  const [data, setData] = useState<any>(null);
  const [handle] = useState(() => (v.asset ? delayRender(`lottie ${v.asset}`) : null));
  useEffect(() => {
    if (!v.asset || handle === null) return;
    fetch(staticFile(v.asset))
      .then((r) => r.json())
      .then((json) => { setData(json); continueRender(handle); })
      .catch((err) => cancelRender(err));
  }, [v.asset, handle]);
  return (
    <AbsoluteFill style={{alignItems: 'center', justifyContent: 'center'}}>
      <div style={{width: 900, height: 900}}>
        {data ? <Lottie animationData={data} loop /> : null}
      </div>
      {v.caption ? (
        <div style={{position: 'absolute', bottom: 120, fontSize: 56, fontWeight: 900, background: t.accent, color: t.bg,
                     padding: '18px 44px', borderRadius: 999}}>{v.caption}</div>
      ) : null}
    </AbsoluteFill>
  );
};
