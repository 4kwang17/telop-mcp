import React from "react";
import {
  AbsoluteFill,
  Audio,
  Img,
  Loop,
  OffthreadVideo,
  Sequence,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";

// Mirrors telop_mcp/anim.py: every property is [[ms, value], ...] relative to the card start.
type Keys = [number, number | string][];
type Style = {
  fill?: string;
  outline?: string;
  outline2?: string;
  glow?: string;
  scale?: number;
  anim?: string[];
};
type Token = {
  text: string;
  spaceAfter: boolean;
  style: Style;
  // line shrink from render_telop (1 = fits); same factor the ASS applies
  fit?: number;
  emphasis: { category: string; strength: number; reason: string } | null;
  kf: { sx: Keys; sy: Keys; alpha: Keys; fill?: Keys; rot?: Keys; rotx?: Keys };
};
type Card = {
  id: string;
  kind: "speech" | "silence";
  from: number;
  durationInFrames: number;
  position: { x: number; y: number; anchor: string } | null;
  lines: Token[][];
};
type Layer = {
  name: string;
  bord: number;
  blur?: number;
  key?: string;
  color?: string;
  alpha?: number;
  offset?: [number, number];
  fill?: boolean;
};
// A window (seconds) where the BGM drops by depthDb, ramped in and out like render.py's _duck_expr.
type Duck = { start: number; end: number; depthDb: number; reason?: string };
export type TelopTimeline = {
  format: string;
  fps: number;
  width: number;
  height: number;
  durationInFrames: number;
  fontFamily: string;
  fontSize: number;
  anchor: string;
  x: number;
  y: number;
  // canvas / 1080x1920 reference (layout.scale in the plan); layers arrive already scaled
  scale?: number;
  enter: string;
  layers: Layer[];
  audio: string | null;
  sfxTrack: string | null;
  // level of the SFX track in dB (render_telop sfx_db); the preview applies the same gain
  sfxDb?: number;
  // an image or a video file in the public dir; a video plays muted and loops every backgroundDurationInFrames
  background: string | null;
  backgroundIsVideo?: boolean;
  backgroundDurationInFrames?: number | null;
  // background music: level in dB (render_telop bgm_db), looped every bgmDurationInFrames, lowered by `ducks`
  bgm?: string | null;
  bgmDb?: number;
  bgmDurationInFrames?: number | null;
  ducks?: Duck[];
  duckRampSeconds?: number;
  cards: Card[];
  sfx: { frame: number; sfx: string; gainDb: number; reason: string }[];
};

const at = (keys: Keys | undefined, t: number, fallback: number | string): number | string => {
  if (!keys || keys.length === 0) return fallback;
  if (t <= keys[0][0]) return keys[0][1];
  for (let i = 0; i < keys.length - 1; i++) {
    const [t0, v0] = keys[i];
    const [t1, v1] = keys[i + 1];
    if (t <= t1) {
      if (typeof v0 === "string") return t < t1 ? v0 : v1;
      const f = (t - t0) / Math.max(1, t1 - t0);
      return v0 + ((v1 as number) - v0) * f;
    }
  }
  return keys[keys.length - 1][1];
};

const TokenSpan: React.FC<{ tok: Token; layer: Layer; t: number; fontSize: number }> = ({ tok, layer, t, fontSize }) => {
  const s = tok.style.scale ?? 1;
  const fit = tok.fit ?? 1;
  const sx = (at(tok.kf.sx, t, s) as number) / s;
  const sy = (at(tok.kf.sy, t, s) as number) / s;
  const alpha = at(tok.kf.alpha, t, 0) as number;
  const rot = at(tok.kf.rot, t, 0) as number;
  const rotx = at(tok.kf.rotx, t, 0) as number;
  const edge = layer.key ? (tok.style as Record<string, string | undefined>)[layer.key] : layer.color;
  const fill = layer.fill ? (at(tok.kf.fill, t, tok.style.fill ?? "#FFFFFF") as string) : "transparent";
  const bord = layer.bord * (0.65 + 0.35 * s) * fit;
  return (
    <span
      style={{
        display: "inline-block",
        fontSize: fontSize * s * fit,
        color: fill,
        WebkitTextStroke: edge ? `${bord * 2}px ${edge}` : undefined,
        paintOrder: "stroke fill",
        opacity: (1 - alpha) * (1 - (layer.alpha ?? 0)),
        transform: `perspective(600px) rotateX(${rotx}deg) rotate(${rot}deg) scale(${sx}, ${sy})`,
        transformOrigin: "50% 60%",
        marginRight: tok.spaceAfter ? fontSize * 0.28 * fit : 0,
        whiteSpace: "pre",
      }}
    >
      {tok.text}
    </span>
  );
};

const CardView: React.FC<{ card: Card; tl: TelopTimeline }> = ({ card, tl }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = (frame / fps) * 1000;
  const pos = card.position ?? { x: tl.x, y: tl.y, anchor: card.kind === "silence" ? "middle" : tl.anchor };
  const enter = card.kind === "speech" && tl.enter === "pop" ? Math.min(1, t / 110) : 1;
  const fadeOut = Math.min(1, Math.max(0, (card.durationInFrames / fps) * 1000 - t) / 110);
  const translateY = pos.anchor === "bottom" ? "-100%" : pos.anchor === "middle" ? "-50%" : "0%";
  return (
    <>
      {tl.layers.map((layer, li) => (
        <div
          key={li}
          style={{
            position: "absolute",
            left: pos.x + (layer.offset?.[0] ?? 0),
            top: pos.y + (layer.offset?.[1] ?? 0) + (1 - enter) * 26 * (tl.scale ?? 1),
            transform: `translate(-50%, ${translateY})`,
            width: tl.width * 0.94,
            textAlign: "center",
            fontFamily: `"${tl.fontFamily}", "Noto Sans CJK KR", "Noto Sans CJK JP", sans-serif`,
            lineHeight: 1.18,
            filter: layer.blur ? `blur(${layer.blur * 0.6}px)` : undefined,
            opacity: Math.min(enter * 1.5, 1) * fadeOut,
          }}
        >
          {card.lines.map((line, i) => (
            <div key={i}>
              {line.map((tok, j) => (
                <TokenSpan key={j} tok={tok} layer={layer} t={t} fontSize={tl.fontSize} />
              ))}
            </div>
          ))}
        </div>
      ))}
    </>
  );
};

const dbToGain = (db: number): number => Math.pow(10, db / 20);
const clamp01 = (v: number): number => Math.min(1, Math.max(0, v));
const VIDEO_EXT = /\.(mp4|mov|m4v|mkv|webm|avi)$/i;

// The preview's BGM gain at time t (s): 1 - (1 - g) * max over windows of a ramped box, g = the deepest window.
export const duckGain = (ducks: Duck[] | undefined, t: number, ramp: number): number => {
  if (!ducks || ducks.length === 0) return 1;
  const g = Math.min(...ducks.map((d) => dbToGain(d.depthDb)));
  let env = 0;
  for (const d of ducks) env = Math.max(env, clamp01((t - d.start) / ramp) * clamp01((d.end - t) / ramp));
  return 1 - (1 - g) * env;
};

const Background: React.FC<{ tl: TelopTimeline }> = ({ tl }) => {
  if (!tl.background) return null;
  const style = { width: "100%", height: "100%", objectFit: "cover" as const };
  const src = staticFile(tl.background);
  if (!(tl.backgroundIsVideo ?? VIDEO_EXT.test(tl.background))) return <Img src={src} style={style} />;
  const clip = <OffthreadVideo src={src} muted style={style} />;
  const len = tl.backgroundDurationInFrames;
  return len && len < tl.durationInFrames ? <Loop durationInFrames={len}>{clip}</Loop> : clip;
};

const Bgm: React.FC<{ tl: TelopTimeline }> = ({ tl }) => {
  const { fps } = useVideoConfig();
  if (!tl.bgm) return null;
  const level = dbToGain(tl.bgmDb ?? -18);
  const ramp = tl.duckRampSeconds ?? 0.15;
  const len = tl.bgmDurationInFrames;
  return (
    <Audio
      src={staticFile(tl.bgm)}
      loop={Boolean(len && len < tl.durationInFrames)}
      // "extend": the volume callback gets the composition frame, not the frame inside the current loop
      loopVolumeCurveBehavior="extend"
      volume={(f) => level * duckGain(tl.ducks, f / fps, ramp)}
    />
  );
};

export const Telop: React.FC<TelopTimeline> = (tl) => (
  <AbsoluteFill style={{ backgroundColor: "#111" }}>
    <Background tl={tl} />
    {tl.audio ? <Audio src={staticFile(tl.audio)} /> : null}
    {tl.sfxTrack ? <Audio src={staticFile(tl.sfxTrack)} volume={dbToGain(tl.sfxDb ?? 0)} /> : null}
    <Bgm tl={tl} />
    {tl.cards.map((card) => (
      <Sequence key={card.id} from={card.from} durationInFrames={card.durationInFrames} layout="none">
        <CardView card={card} tl={tl} />
      </Sequence>
    ))}
  </AbsoluteFill>
);
