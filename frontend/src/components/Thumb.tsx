import { useEffect, useState } from "react";

/** Waits before a small picture that did not load is asked for again, in ms. After the last
 *  one it is left alone: a file that cannot be read is not asked for every minute for ever. */
export const THUMB_RETRY_MS = [1500, 4000, 10_000, 30_000, 60_000];

interface Props {
  src: string;
  /** Changes when the server is known to answer again: a picture that had been given up
   *  is asked for once more. */
  epoch?: number;
}

/** A small picture made by the server. One that does not load (the server was restarting, the
 *  network dropped for a moment) is asked for again a few times, further and further apart:
 *  a tile must not stay "unavailable" for good because of ten bad seconds. */
export function Thumb({ src, epoch = 0 }: Props) {
  const [attempt, setAttempt] = useState(0);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    setAttempt(0);
    setFailed(false);
  }, [src, epoch]);
  useEffect(() => {
    if (!failed) return;
    const wait = THUMB_RETRY_MS[attempt];
    if (wait === undefined) return; // given up
    const timer = window.setTimeout(() => {
      setFailed(false);
      setAttempt((n) => n + 1);
    }, wait);
    return () => window.clearTimeout(timer);
  }, [failed, attempt]);
  if (failed) return <span className="tile-wait" data-testid="thumb-failed">aperçu indisponible</span>;
  // a new element for each try: an element whose load failed does not load again by itself
  return <img key={`${epoch}|${attempt}`} src={src} alt="" loading="lazy" draggable={false} onError={() => setFailed(true)} />;
}
