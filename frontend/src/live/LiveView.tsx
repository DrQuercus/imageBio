/** The Live mode: follow an acquisition session as its images arrive.
 *
 *  The session is designated by the address ("#live=<directory>"): opening that link watches
 *  the directory (or finds the watch one already has on it). The server scans; this page asks
 *  every few seconds for what changed since the last change it knows. */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError, isAbort } from "../api/client";
import { describeError, isUnreachable, type Problem } from "../api/errors";
import { ErrorBanner } from "../components/ErrorBanner";
import type { LiveHistory, LiveSummary, LiveWatch, Me } from "../api/types";
import { FileBrowser } from "../components/FileBrowser";
import { AlertsPanel } from "./AlertsPanel";
import { ImageGrid } from "./ImageGrid";
import { RateGraph } from "./RateGraph";
import { StatsBar } from "./StatsBar";
import { IcePanel } from "./IcePanel";
import { StatsView } from "./Charts";
import { MicroscopePanel } from "./MicroscopePanel";
import { ProcessingPanel } from "./ProcessingPanel";
import { ReportPanel } from "./ReportPanel";
import { QualityPanel } from "./QualityPanel";
import { StageMap } from "./StageMap";
import {
  arrangeItems,
  CATEGORY_VIEWS,
  type CategoryView,
  FILTER_LABELS,
  filterItems,
  formatLiveLink,
  iceSummary,
  type ItemFilter,
  type ItemMap,
  mergeItems,
  nextPollDelay,
  NO_RULES,
  orderItems,
  qualitySummary,
  SORT_LABELS,
  type SortKey,
} from "./store";

const PAGE = 2000;

interface Props {
  /** Directory designated by the address, or null when none is chosen yet. */
  dir: string | null;
  /** Leave for the viewer, on a file or on what it was showing before. */
  onViewer: (path?: string) => void;
  onSettings: () => void;
}

export function LiveView({ dir, onViewer, onSettings }: Props) {
  const [me, setMe] = useState<Me | null>(null);
  const [watches, setWatches] = useState<LiveWatch[]>([]);
  const [watch, setWatch] = useState<LiveWatch | null>(null);
  const [summary, setSummary] = useState<LiveSummary | null>(null);
  const receivedAt = useRef(0);
  const [items, setItems] = useState<ItemMap>(new Map());
  const [history, setHistory] = useState<LiveHistory | null>(null);
  const [error, setError] = useState<Problem | null>(null);
  /** The server did not answer the last turn: said in the status bar, and asked again. */
  const [lost, setLost] = useState(false);
  /** Counts the times the server answered again after a silence. */
  const [recovered, setRecovered] = useState(0);
  const [retries, setRetries] = useState(0);
  const [browsed, setBrowsed] = useState<string | null>(null);
  const [newestFirst, setNewestFirst] = useState(true);
  const [sortKey, setSortKey] = useState<SortKey>("time");
  const [filter, setFilter] = useState<ItemFilter>("all");
  const [category, setCategory] = useState<CategoryView>("data");
  const [view, setView] = useState<"grid" | "map" | "stats">("grid");
  const [tile, setTile] = useState(180);
  const onError = useCallback((e: unknown) => setError(describeError(e)), []);
  const retry = useCallback(() => {
    setError(null);
    setRetries((n) => n + 1);
  }, []);

  const refreshWatches = useCallback(() => {
    api.live.watches().then(setWatches).catch(onError);
  }, [onError]);

  useEffect(() => {
    api.me().then(setMe).catch(onError);
    refreshWatches();
  }, [refreshWatches, onError, retries]);

  // ── the session of the address: watch it (again) ───────────────────────────
  useEffect(() => {
    setWatch(null);
    setSummary(null);
    setItems(new Map());
    setHistory(null);
    if (!dir) return;
    const controller = new AbortController();
    api.live
      .start(dir, controller.signal)
      .then((w) => {
        setWatch(w);
        setError(null);
        refreshWatches();
      })
      .catch((e) => !isAbort(e) && onError(e));
    return () => controller.abort();
  }, [dir, refreshWatches, onError, retries]);

  // ── follow it: one loop, each turn asks for what changed since the last one ──
  const watchId = watch?.id ?? null;
  const categories = CATEGORY_VIEWS.find((v) => v.key === category)?.categories ?? "data,image";
  useEffect(() => {
    if (watchId === null) return;
    setItems(new Map()); // another session, or another kind of image: nothing of the previous one
    const controller = new AbortController();
    let timer = 0;
    let since = 0;
    let known: ItemMap = new Map();
    let historyAt = -1;
    let failures = 0;
    let running = false;
    /** What this loop last said went wrong: taken back as soon as a turn goes well. */
    let said: Problem | null = null;
    const turn = async () => {
      running = true;
      try {
        const s = await api.live.summary(watchId, controller.signal);
        receivedAt.current = performance.now();
        setSummary(s);
        // stopped, or started again, from another tab: the list and the status bar follow
        setWatch((w) => {
          if (!w || w.id !== s.watch.id || w.active === s.watch.active) return w;
          refreshWatches();
          return s.watch;
        });
        while (s.seq > since) {
          const page = await api.live.items(watchId, since, PAGE, controller.signal, categories);
          known = mergeItems(known, page.items);
          since = page.seq;
          if (!page.more) break;
        }
        setItems(known);
        if (s.seq !== historyAt) {
          historyAt = s.seq;
          setHistory(await api.live.history(watchId, 60, controller.signal));
        }
        if (failures > 0) setRecovered((n) => n + 1);
        failures = 0;
        setLost(false);
        if (said) {
          const mine = said;
          said = null;
          setError((shown) => (shown === mine ? null : shown)); // not a message of something else
        }
      } catch (e) {
        if (isAbort(e)) return;
        if (isUnreachable(e)) {
          // nothing answered: the session is probably still there. Said in the status bar,
          // what is on screen stays, and the next turn asks again, later and later.
          failures += 1;
          setLost(true);
        } else if (e instanceof ApiError && (e.status === 404 || e.status === 401 || e.status === 403)) {
          // the watch was forgotten elsewhere, its folder is gone or closed, or the session
          // with the server is over: asking again every three seconds would change nothing
          onError(e);
          setLost(false);
          if (e.status !== 401) {
            setWatch(null);
            setSummary(null);
            refreshWatches();
          }
          return;
        } else {
          // the server answered that it could not, this time: said, and taken back when it can
          said = describeError(e);
          setError(said);
        }
      } finally {
        running = false;
      }
      if (!controller.signal.aborted) timer = window.setTimeout(turn, nextPollDelay(failures));
    };
    // The network is back, or the tab is looked at again: a loop that was waiting longer and
    // longer for a server that did not answer asks at once.
    const hurry = () => {
      if (running || failures === 0 || controller.signal.aborted || document.visibilityState === "hidden") return;
      window.clearTimeout(timer);
      void turn();
    };
    window.addEventListener("online", hurry);
    window.addEventListener("focus", hurry);
    document.addEventListener("visibilitychange", hurry);
    void turn();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
      window.removeEventListener("online", hurry);
      window.removeEventListener("focus", hurry);
      document.removeEventListener("visibilitychange", hurry);
      setLost(false);
    };
  }, [watchId, categories, onError, refreshWatches]);

  const ordered = useMemo(() => orderItems(items), [items]);
  const reference = summary?.ice.reference ?? null;
  const calibrated = summary?.ice.calibrated ?? false;
  const mfp = summary?.ice.mfp_nm ?? null;
  const ice = useMemo(() => iceSummary(ordered, reference), [ordered, reference]);
  const rulesKey = JSON.stringify(summary?.quality ?? NO_RULES);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const rules = useMemo(() => summary?.quality ?? NO_RULES, [rulesKey]);
  const quality = useMemo(() => qualitySummary(ordered, rules, reference), [ordered, rules, reference]);
  const shown = useMemo(
    () => arrangeItems(filterItems(ordered, filter, reference, calibrated, rules), sortKey, newestFirst, reference),
    [ordered, filter, sortKey, newestFirst, reference, calibrated, rules],
  );
  const open = (path: string | null) => {
    const link = formatLiveLink(path);
    // The folder the address already names: no change of address, so nothing would happen;
    // yet its watch may be gone (forgotten from another tab), and this is how one asks again.
    if (window.location.hash === link) retry();
    else window.location.hash = link;
  };
  const stop = (w: LiveWatch) => {
    api.live
      .stop(w.id)
      .then((stopped) => {
        if (watch?.id === stopped.id) setWatch(stopped);
        refreshWatches();
      })
      .catch(onError);
  };
  const forget = (w: LiveWatch) => {
    api.live
      .forget(w.id)
      .then(() => {
        if (watch?.id === w.id) open(null); // nothing left to show of it
        refreshWatches();
      })
      .catch(onError);
  };

  return (
    <div className="app live" data-testid="live">
      <header className="topbar">
        <span className="logo">imageBio</span>
        <div className="group">
          <button onClick={() => onViewer()} data-testid="mode-viewer">Visionneuse</button>
          <button className="on" data-testid="mode-live">Live</button>
          <button onClick={onSettings} data-testid="mode-settings">Paramètres</button>
        </div>
        <span className="session" data-testid="live-session" title={watch?.path}>{watch ? watch.path : "aucune session"}</span>
        <span className="spacer" />
        {me && me.auth_mode !== "none" && <span className="user">{me.user}</span>}
      </header>

      <aside className="left">
        <section className="panel" data-testid="watches">
          <div className="panel-title">Sessions suivies</div>
          {watches.length === 0 && <div className="hint">Aucune. Choisissez un dossier ci-dessous.</div>}
          {watches.map((w) => (
            <div key={w.id} className={`watch${watch?.id === w.id ? " active" : ""}`}>
              <button className="row" onClick={() => open(w.path)} title={w.path}>
                <span className={`beacon ${w.active ? "fresh" : "none"}`} />
                <span className="name">{w.path}</span>
              </button>
              {w.active ? (
                <button className="watch-stop" onClick={() => stop(w)} title="Arrêter la surveillance (l'index est conservé)" aria-label={`Arrêter ${w.path}`}>
                  ■
                </button>
              ) : (
                <button className="watch-stop" onClick={() => forget(w)} title="Oublier cette session (son index est effacé si personne d'autre ne la suit)" aria-label={`Oublier ${w.path}`}>
                  ✕
                </button>
              )}
            </div>
          ))}
        </section>
        {watch && summary && <ReportPanel key={watch.id} watchId={watch.id} session={watch.path} last={summary.reports.last} onError={onError} />}
        {watch?.active && <AlertsPanel watchId={watch.id} firing={summary?.alerts ?? []} onError={onError} />}
        {watch && summary && <IcePanel watchId={watch.id} ice={summary.ice} onError={onError} />}
        {watch && summary && <QualityPanel watchId={watch.id} rules={rules} mfp={mfp} onError={onError} />}
        {watch && summary && <ProcessingPanel key={watch.id} watchId={watch.id} state={summary.processing} onError={onError} />}
        {watch && summary && <MicroscopePanel watchId={watch.id} microscope={summary.microscope} onError={onError} />}
        <div className="live-browser">
          <FileBrowser current={null} onOpen={onViewer} onError={onError} onDirectory={setBrowsed} />
          <button className="watch-here" disabled={!browsed} onClick={() => open(browsed)} data-testid="watch-here">
            Surveiller ce dossier
          </button>
        </div>
      </aside>

      <main className="center live-main">
        <ErrorBanner problem={error} onClose={() => setError(null)} onRetry={retry} />
        {watch && summary ? (
          <>
            <StatsBar summary={summary} ice={ice} quality={quality} receivedAt={receivedAt.current} />
            <RateGraph history={history} />
            <div className="grid-bar">
              <span data-testid="grid-count">
                {shown.length !== ordered.length ? `${shown.length.toLocaleString("fr-FR")} sur ` : ""}
                {ordered.length.toLocaleString("fr-FR")} image{ordered.length > 1 ? "s" : ""}
              </span>
              <select value={category} onChange={(e) => setCategory(e.target.value as CategoryView)} aria-label="Images montrées" data-testid="grid-category">
                {CATEGORY_VIEWS.map((v) => (
                  <option key={v.key} value={v.key}>{v.label}</option>
                ))}
              </select>
              <select value={sortKey} onChange={(e) => setSortKey(e.target.value as SortKey)} aria-label="Trier par" data-testid="grid-sort">
                {(Object.keys(SORT_LABELS) as SortKey[]).map((k) => (
                  <option key={k} value={k}>{SORT_LABELS[k]}</option>
                ))}
              </select>
              <button className={newestFirst ? "on" : ""} onClick={() => setNewestFirst((v) => !v)} data-testid="order">
                {sortKey === "time" ? (newestFirst ? "Les plus récentes d'abord" : "Dans l'ordre d'acquisition") : newestFirst ? "Décroissant" : "Croissant"}
              </button>
              <select value={filter} onChange={(e) => setFilter(e.target.value as ItemFilter)} aria-label="Filtrer" data-testid="grid-filter">
                {(Object.keys(FILTER_LABELS) as ItemFilter[]).map((k) => (
                  <option key={k} value={k}>{FILTER_LABELS[k]}</option>
                ))}
              </select>
              <button className={view === "map" ? "on" : ""} onClick={() => setView((v) => (v === "map" ? "grid" : "map"))} data-testid="map-toggle"
                title="Positions de platine des images montrées, colorées selon les seuils d'acceptation">
                Carte
              </button>
              <button className={view === "stats" ? "on" : ""} onClick={() => setView((v) => (v === "stats" ? "grid" : "stats"))} data-testid="stats-toggle"
                title="Graphiques des images montrées : défocus, CTF, glace, mouvement, par carré de grille">
                Graphiques
              </button>
              <span className="spacer" />
              <label className="tile-size">
                Taille
                <input type="range" min={100} max={320} step={20} value={tile} onChange={(e) => setTile(Number(e.target.value))} aria-label="Taille des vignettes" />
              </label>
            </div>
            {view === "map" ? (
              <StageMap items={shown} rules={rules} reference={reference} onOpen={onViewer} />
            ) : view === "stats" ? (
              <StatsView items={shown} rules={rules} reference={reference} />
            ) : (
              <ImageGrid items={shown} tile={tile} reference={reference} calibrated={calibrated} mfp={mfp} rules={rules} onOpen={onViewer} epoch={recovered} />
            )}
          </>
        ) : (
          <div className="empty" data-testid="live-empty">
            {dir && !error ? "Ouverture de la session…" : "Choisissez un dossier à surveiller dans la liste de gauche."}
          </div>
        )}
      </main>

      <footer className="status">
        <span>{watch ? (watch.active ? "surveillance active" : "surveillance arrêtée : l'index n'est plus mis à jour") : ""}</span>
        {lost && (
          <span className="warn" role="status" data-testid="live-lost">
            le serveur ne répond pas : ce qui est affiché date de la dernière réponse, nouvelle tentative en cours…
          </span>
        )}
        <span className="spacer" />
        <span>{summary?.scanner.cycle_ms != null ? `dernier passage en ${summary.scanner.cycle_ms.toFixed(0)} ms` : ""}</span>
      </footer>
    </div>
  );
}
