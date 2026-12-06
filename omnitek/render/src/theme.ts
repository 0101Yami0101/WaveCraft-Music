import {loadFont as inter} from '@remotion/google-fonts/Inter';
import {loadFont as spaceGrotesk} from '@remotion/google-fonts/SpaceGrotesk';
import {loadFont as sora} from '@remotion/google-fonts/Sora';
import {loadFont as manrope} from '@remotion/google-fonts/Manrope';
import {loadFont as jetbrains} from '@remotion/google-fonts/JetBrainsMono';
import {loadFont as fredoka} from '@remotion/google-fonts/Fredoka';
import {loadFont as nunito} from '@remotion/google-fonts/Nunito';

// Fonts load from Google Fonts at render time (the render container has no
// secrets; these are font files only).
const FONTS: Record<string, string> = {
  inter: inter().fontFamily,
  space_grotesk: spaceGrotesk().fontFamily,
  sora: sora().fontFamily,
  manrope: manrope().fontFamily,
};
const MONO = jetbrains().fontFamily;
// OmniteK's brand type: Fredoka (rounded, friendly) for big words, captions, word tiles and numbers;
// Nunito ExtraBold/Black for labels. Fixed for every episode (colours vary, the type doesn't).
const DISPLAY = fredoka('normal', {weights: ['500', '600', '700'], subsets: ['latin']}).fontFamily;
const LABEL = nunito('normal', {weights: ['700', '800', '900'], subsets: ['latin']}).fontFamily;

// Colour roles (video/themes.py sends the values):
//   accent / accent2   the subjects: brand cyan plus the episode's second colour
//   haze / glow        the backdrop: a quiet steel blue, so subjects stand out against it
//   good / bad / warn  meaning: right/fast, wrong/slow, caution (same in every episode)
//   gold               highlights on numbers and winners
export type Theme = {
  bg: string; bg2: string; panel: string; accent: string; accent2: string;
  text: string; muted: string; font: string; mono: string; motif: string; display: string;
  haze: string; glow: string; good: string; bad: string; warn: string; gold: string;
};

const DEFAULT = {
  bg: '#050a14', bg2: '#0e1a2c', panel: 'rgba(255,255,255,0.07)', accent: '#00e8f5', accent2: '#ffbe3d',
  text: '#f3f8ff', muted: '#9fb3c8', font: 'inter', motif: 'grid',
  haze: '#3b5578', glow: '#7fa8d6', good: '#2ee6a6', bad: '#ff4d6d', warn: '#ff9f43', gold: '#ffd166',
};

export const rgb = (hex: string) => {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex || '');
  const n = m ? parseInt(m[1], 16) : 0;
  return `${(n >> 16) & 255},${(n >> 8) & 255},${n & 255}`;
};

export const resolveTheme = (t: any): Theme => {
  const merged = {...DEFAULT, ...(t || {})};
  return {...merged, font: LABEL, display: DISPLAY, mono: MONO} as Theme;
};
