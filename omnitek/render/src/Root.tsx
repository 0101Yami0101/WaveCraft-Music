import React from 'react';
import {Composition} from 'remotion';
import {Episode} from './Episode';
import {Thumbnail} from './Thumbnail';
import {ShortThumb} from './ShortThumb';
import {FilmThumb} from './FilmThumb';
import {CastGallery} from './CastGallery';
import {ObjectSheet} from './ObjectSheet';
import {Reel} from './reel/Reel';

// Props come from video/props.py (props.json). The length is whatever the
// timeline says, so the composition is sized from its props.
const placeholder = {
  title: 'OmniteK',
  theme: {},
  audio: null,
  timeline: {fps: 30, total_frames: 150},
  scenes: [],
  chapters: [],
};

export const RemotionRoot: React.FC = () => (
  <>
  <Composition
    id="Thumbnail"
    component={Thumbnail as any}
    width={1280}
    height={720}
    fps={30}
    durationInFrames={1}
    defaultProps={{text: 'OMNITEK', kicker: 'EXPLAINED', image: null, theme: {}} as any}
  />
  <Composition
    id="ShortThumb"
    component={ShortThumb as any}
    width={1080}
    height={1920}
    fps={30}
    durationInFrames={1}
    defaultProps={{text: 'HOW AI WORKS', highlight: 'AI', icon: 'brain', mood: 'shocked', pose: 'point'} as any}
  />
  <Composition
    id="FilmThumb"
    component={FilmThumb as any}
    width={1080}
    height={1920}
    fps={30}
    durationInFrames={1}
    defaultProps={{text: 'SATELLITES EAT AIR', highlight: 'AIR'} as any}
  />
  <Composition
    id="CastGallery"
    component={CastGallery as any}
    width={1920}
    height={1080}
    fps={30}
    durationInFrames={1}
    defaultProps={{members: []} as any}
  />
  <Composition
    id="ObjectSheet"
    component={ObjectSheet as any}
    width={1920}
    height={1000}
    fps={30}
    durationInFrames={1}
    defaultProps={{objects: {}, names: []} as any}
  />
  <Composition
    id="Episode"
    component={Episode as any}
    width={1920}
    height={1080}
    fps={30}
    durationInFrames={150}
    defaultProps={placeholder as any}
    calculateMetadata={({props}: any) => ({
      durationInFrames: Math.max(1, props.timeline?.total_frames ?? 150),
      fps: props.timeline?.fps ?? 30,
    })}
  />
  <Composition
    id="Reel"
    component={Reel as any}
    width={1920}
    height={1080}
    fps={30}
    durationInFrames={150}
    defaultProps={{...placeholder, beats: []} as any}
    calculateMetadata={({props}: any) => ({
      durationInFrames: Math.max(1, props.timeline?.total_frames ?? 150),
      fps: props.timeline?.fps ?? 30,
      // a Short is 1080x1920 (video/stage.py VIEWS "portrait")
      width: props.view?.screen?.[0] ?? 1920,
      height: props.view?.screen?.[1] ?? 1080,
    })}
  />
  </>
);
