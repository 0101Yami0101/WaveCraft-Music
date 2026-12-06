import {createContext, useContext} from 'react';
import {useVideoConfig} from 'remotion';

// Inside a <Sequence>, useVideoConfig().durationInFrames is the WHOLE video's
// length, not the scene's (found in the first motion preview: items timed over
// "60% of the scene" appeared ~17 s late). Episode provides each scene's own
// length here; scene components use useSceneConfig() instead.
export const SceneLength = createContext<number>(0);

export const useSceneConfig = () => {
  const config = useVideoConfig();
  const frames = useContext(SceneLength);
  return {...config, durationInFrames: frames || config.durationInFrames};
};
