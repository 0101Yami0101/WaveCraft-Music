import React from 'react';
import {Robot} from './Robot';
import {Person} from './Person';
import {Animal} from './Animal';
import {Creature} from './Creature';

// Any character on the stage, by role (video/stage.py ROLES): a dressed-up person, a robot built from parts, an
// animal mascot, or a living object (the thing itself with a face and limbs). `look` says how it's built.
// The size box is the robot's (360x560 drawn in a 440x620 view); a person's taller box is matched to it.
export const ROLES = ['human', 'robot', 'animal', 'creature'];

export const CastMember: React.FC<{role?: string; look?: any; icon?: string; color: string; height: number; f: number;
                                    pose?: string; mood?: string; lookAt?: [number, number]; prop?: string | null; act?: number}> =
  ({role = 'human', look = {}, icon = 'sparkles', color, height, f, pose = 'talk', mood = 'calm', lookAt = [0, 0], prop = null, act = 999}) => {
  switch (role) {
    case 'robot':
      return <Robot mood={mood} pose={pose} color={color} height={height} f={f} look={lookAt} prop={prop} act={act} build={look} />;
    case 'animal':
      return <Animal look={look} height={height} f={f} pose={pose} mood={mood} lookAt={lookAt} prop={prop} act={act} />;
    case 'creature':
      return <Creature icon={look.icon || icon} look={look} color={color} height={height} f={f} pose={pose} mood={mood} lookAt={lookAt} prop={prop} act={act} />;
    default:
      return <Person look={look} color={color} height={height} f={f} pose={pose} mood={mood} lookAt={lookAt} prop={prop} act={act} />;
  }
};
