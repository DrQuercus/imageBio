import type { DatasetInfoResponse, PlaneIndex, PlaneStats } from "../api/types";
import type { HoverInfo } from "../viewer/ViewerCanvas";
import { formatValue } from "./ContrastPanel";
import { Panel } from "./Panel";

const AXES: { key: keyof PlaneIndex; size: "t" | "c" | "z"; label: string }[] = [
  { key: "t", size: "t", label: "Frame" },
  { key: "z", size: "z", label: "Coupe" },
  { key: "c", size: "c", label: "Canal" },
];

interface StackProps {
  info: DatasetInfoResponse["info"];
  index: PlaneIndex;
  onChange: (index: PlaneIndex) => void;
  playing: boolean;
  onPlay: (playing: boolean) => void;
  fps: number;
  onFps: (fps: number) => void;
  /** Last frame of the average shown (it starts at the current frame), or null. */
  averageEnd: number | null;
}

/** Sliders for the axes that have more than one plane, and the player. */
export function StackControls({ info, index, onChange, playing, onPlay, fps, onFps, averageEnd }: StackProps) {
  const axes = AXES.filter((a) => info.shape[a.size] > 1 && !(a.key === "c" && info.rgb));
  if (!axes.length) return null;
  const canPlay = info.shape.t > 1 || info.shape.z > 1;
  return (
    <Panel id="stack" title="Pile" summary={axes.map((a) => `${a.label.toLowerCase()} ${index[a.key] + 1} / ${info.shape[a.size]}`).join(" · ")}>
      {axes.map((a) => (
        <label key={a.key} className="slider">
          <span data-testid={`${a.key}-label`}>
            {a.key === "t" && averageEnd !== null
              ? `Frames ${index.t + 1}–${averageEnd + 1} / ${info.shape.t}`
              : `${a.label} ${index[a.key] + 1} / ${info.shape[a.size]}`}
          </span>
          <input type="range" min={0} max={info.shape[a.size] - 1} value={index[a.key]} data-testid={`${a.key}-slider`}
            onChange={(e) => onChange({ ...index, [a.key]: Number(e.target.value) })} />
        </label>
      ))}
      {canPlay && (
        <div className="buttons">
          <button className={playing ? "on" : ""} data-testid="play" title="Lecture (Espace)" onClick={() => onPlay(!playing)}>
            {playing ? "❚❚ Pause" : "▶ Lecture"}
          </button>
          <label className="fps">
            <input type="number" min={1} max={60} value={fps} aria-label="Images par seconde"
              onChange={(e) => onFps(Math.min(60, Math.max(1, e.target.valueAsNumber || 1)))} />
            img/s
          </label>
        </div>
      )}
    </Panel>
  );
}

/** Where a pixel size comes from, in words. */
export const SOURCES: Record<string, string> = {
  header: "en-tête du fichier",
  extended_header: "en-tête étendu",
  metadata: "métadonnées",
  sidecar: "fichier annexe",
  user: "saisie",
  default: "inconnue",
};

interface InfoProps {
  response: DatasetInfoResponse;
  stats: PlaneStats | null;
}

/** What is known about the file, including the pixel size it gives and where that comes
 *  from (the size in effect, and the one typed, are in the scale panel). */
export function InfoPanel({ response, stats }: InfoProps) {
  const { info, file } = response;
  const cal = info.calibration.x;
  const s = info.shape;
  const dims = [`${s.x} × ${s.y}`, s.z > 1 && `Z ${s.z}`, s.t > 1 && `T ${s.t}`, s.c > 1 && `C ${s.c}`].filter(Boolean).join(" · ");
  return (
    <Panel id="info" title="Fichier" summary={`${s.x} × ${s.y} · ${info.format.toUpperCase()}`}>
      <dl>
        <dt>Nom</dt>
        <dd title={response.path}>{file.name}</dd>
        <dt>Dimensions</dt>
        <dd>{dims}</dd>
        <dt>Type</dt>
        <dd>{info.format.toUpperCase()} · {info.dtype} · {info.stack_kind}</dd>
        <dt>Pixel</dt>
        <dd data-testid="pixel-size" className={cal.known ? "" : "warn"}>
          {cal.known ? `${formatValue(cal.value)} ${cal.unit}/px (${SOURCES[cal.source] ?? cal.source})` : "taille inconnue"}
        </dd>
        {stats && (
          <>
            <dt>Moyenne</dt>
            <dd data-testid="mean-std">{formatValue(stats.mean)} ± {formatValue(stats.std)}</dd>
            <dt>Min / max</dt>
            <dd>{formatValue(stats.min)} / {formatValue(stats.max)}</dd>
            {stats.n_nan + stats.n_posinf + stats.n_neginf > 0 && (
              <>
                <dt>Non finis</dt>
                <dd className="warn">{stats.n_nan} NaN, {stats.n_posinf + stats.n_neginf} Inf</dd>
              </>
            )}
          </>
        )}
      </dl>
      {info.warnings.length > 0 && (
        <ul className="warnings" data-testid="warnings">
          {info.warnings.map((w) => (
            <li key={w}>{w}</li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

interface StatusProps {
  hover: HoverInfo | null;
  /** Zoom of the image on screen; null: no image. */
  zoom: number | null;
  level: number;
  ruler: string | null;
  onFit: () => void;
  onOneToOne: () => void;
  /** Multiply the zoom by this factor. */
  onZoom: (factor: number) => void;
}

/** Under the image: what is under the cursor on the left; on the right the zoom, next to the
 *  buttons that change it. */
export function StatusBar({ hover, zoom, level, ruler, onFit, onOneToOne, onZoom }: StatusProps) {
  const none = zoom === null;
  return (
    <footer className="status" data-testid="status">
      <span data-testid="hover-xy">{hover ? `x ${hover.x}  y ${hover.y}` : "x —  y —"}</span>
      <span data-testid="hover-value">
        {hover && hover.values.length ? hover.values.map(formatValue).join(", ") : "—"}
        {hover && hover.bin > 1 ? ` (moyenne ${hover.bin}×${hover.bin})` : ""}
      </span>
      {ruler && <span data-testid="ruler-length">{ruler}</span>}
      <span className="spacer" />
      <span data-testid="level">{zoom === null ? "" : level > 1 ? `binning ${level}×` : "pleine résolution"}</span>
      <span className="zoom-controls">
        <button onClick={onFit} disabled={none} title="Ajuster l'image à la fenêtre (F)" data-testid="fit">Ajuster</button>
        <button onClick={onOneToOne} disabled={none} title="1 pixel de l'image = 1 pixel de l'écran (1)" data-testid="one-to-one">1:1</button>
        <button onClick={() => onZoom(1 / 1.25)} disabled={none} title="Zoom arrière (−)" aria-label="Zoom arrière">−</button>
        <span className="zoom-value" data-testid="zoom">{zoom ? `${(zoom * 100).toFixed(zoom < 0.1 ? 1 : 0)} %` : "—"}</span>
        <button onClick={() => onZoom(1.25)} disabled={none} title="Zoom avant (+)" aria-label="Zoom avant">+</button>
      </span>
    </footer>
  );
}
