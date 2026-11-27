/** Where on the grid each image was taken: the stage positions EPU records, coloured by the
 *  verdict of the acceptance thresholds.
 *
 *  Drawn on a canvas: a long collection has tens of thousands of images, and one element of the
 *  page per image took seconds to open and a tenth of a second at every turn of the session. */

import { useEffect, useMemo, useRef, useState } from "react";
import type { LiveItem, QualityRules } from "../api/types";
import { niceLength } from "../viewer/view";
import { fitStage, nearestPoint, rejections, stagePoints, verdict } from "./store";

interface Props {
  items: LiveItem[];
  rules: QualityRules;
  reference: number | null;
  onOpen: (path: string) => void;
}

const RADIUS = 5;
/** How near the cursor must be to a point to take it, in pixels. */
const REACH = 9;
const COLOURS = { accepted: "#4dffa6", rejected: "#ff5d73", unjudged: "#7c8fa2" } as const;
type Mark = keyof typeof COLOURS;
/** Drawn in this order: what was rejected ends on top, where it is seen. */
const ORDER: Mark[] = ["unjudged", "accepted", "rejected"];

export function StageMap({ items, rules, reference, onOpen }: Props) {
  const boxRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [box, setBox] = useState({ width: 0, height: 0 });
  const [over, setOver] = useState(-1);
  useEffect(() => {
    const el = boxRef.current;
    if (!el) return;
    const observer = new ResizeObserver(() => setBox({ width: el.clientWidth, height: el.clientHeight }));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  const points = useMemo(() => stagePoints(items), [items]);
  const marks = useMemo<Mark[]>(() => points.map((p) => verdict(p.item, rules, reference) ?? "unjudged"), [points, rules, reference]);
  const { xy, scale } = useMemo(() => fitStage(points, box.width, box.height), [points, box.width, box.height]);
  const bar = scale > 0 ? niceLength(120 / scale) : 0; // µm, about 120 pixels long

  useEffect(() => {
    const canvas = canvasRef.current;
    const ctx = canvas?.getContext("2d");
    if (!canvas || !ctx) return;
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.max(1, Math.round(box.width * dpr));
    canvas.height = Math.max(1, Math.round(box.height * dpr));
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, box.width, box.height);
    ctx.lineWidth = 1;
    ctx.strokeStyle = "#05080c";
    for (const mark of ORDER) {
      ctx.fillStyle = COLOURS[mark];
      ctx.beginPath();
      for (let k = 0; k < xy.length; k++) {
        if (marks[k] !== mark) continue;
        const [x, y] = xy[k]!;
        ctx.moveTo(x + RADIUS, y);
        ctx.arc(x, y, RADIUS, 0, 2 * Math.PI);
      }
      ctx.fill();
      ctx.stroke();
    }
    const at = xy[over];
    if (at) {
      ctx.strokeStyle = "#fff";
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(at[0], at[1], RADIUS + 1, 0, 2 * Math.PI);
      ctx.stroke();
    }
  }, [xy, marks, box.width, box.height, over]);

  // Hooks for the end-to-end tests and for diagnostics in the console.
  useEffect(() => {
    const hooks = window as unknown as Record<string, unknown>;
    hooks.__imagebioStage = () => xy.map(([x, y], k) => ({ x, y, name: points[k]!.item.name, verdict: marks[k] }));
    return () => {
      delete hooks.__imagebioStage;
    };
  }, [xy, points, marks]);

  const find = (e: React.MouseEvent) => {
    const rect = boxRef.current?.getBoundingClientRect();
    // of images taken at the same place, the one drawn on top
    return rect ? nearestPoint(xy, e.clientX - rect.left, e.clientY - rect.top, REACH, (k) => ORDER.indexOf(marks[k]!)) : -1;
  };
  const shown = over >= 0 && over < points.length ? points[over]! : null;
  const why = shown && marks[over] === "rejected" ? rejections(shown.item, rules, reference) : [];
  const place = shown ? xy[over]! : null;
  const counts = { accepted: 0, rejected: 0, unjudged: 0 };
  for (const mark of marks) counts[mark] += 1;

  return (
    <div className={`stage-map${shown?.item.state === "complete" ? " pointing" : ""}`} ref={boxRef} data-testid="stage-map"
      data-points={points.length} data-accepted={counts.accepted} data-rejected={counts.rejected}
      onMouseMove={(e) => setOver(find(e))} onMouseLeave={() => setOver(-1)}
      onClick={(e) => {
        const item = points[find(e)]?.item;
        if (item?.state === "complete") onOpen(item.path);
      }}>
      {points.length === 0 && <div className="grid-empty">Aucune position de platine dans les métadonnées de ces images.</div>}
      <canvas ref={canvasRef} role="img" aria-label={`Carte des acquisitions : ${points.length} positions, ${counts.rejected} rejetées`} data-testid="stage-canvas" />
      {bar > 0 && (
        // positions are set through the style object (CSSOM), which the page's CSP allows
        <div className="stage-bar">
          <span>{bar >= 1000 ? `${bar / 1000} mm` : `${bar} µm`}</span>
          <i style={{ width: bar * scale }} />
        </div>
      )}
      {shown && place && (
        <div className={`stage-tip${place[0] > box.width / 2 ? " left" : ""}`} style={{ left: place[0], top: place[1] }} data-testid="stage-tip">
          <strong>{shown.item.name}</strong>
          {why.map((line) => (
            <span key={line}>{line}</span>
          ))}
        </div>
      )}
    </div>
  );
}
