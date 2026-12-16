import { Composition } from "remotion";
import { Telop, TelopTimeline } from "./Telop";

// An empty timeline so the Studio opens without props; real renders pass
// --props=<render_telop output>/remotion/timeline.json --public-dir=<same folder>
const empty: TelopTimeline = {
  format: "telop-remotion/1",
  fps: 30,
  width: 1080,
  height: 1920,
  durationInFrames: 90,
  fontFamily: "Noto Sans CJK KR Black",
  fontSize: 96,
  anchor: "bottom",
  x: 540,
  y: 1500,
  enter: "pop",
  layers: [{ name: "inner", bord: 8, key: "outline", fill: true }],
  audio: null,
  sfxTrack: null,
  background: null,
  cards: [],
  sfx: [],
};

export const RemotionRoot: React.FC = () => (
  <Composition
    id="Telop"
    component={Telop}
    defaultProps={empty}
    durationInFrames={empty.durationInFrames}
    fps={empty.fps}
    width={empty.width}
    height={empty.height}
    calculateMetadata={({ props }) => ({
      durationInFrames: props.durationInFrames,
      fps: props.fps,
      width: props.width,
      height: props.height,
    })}
  />
);
