import { useEffect, useRef, useState } from "react";
import { api, isAbort } from "../api/client";
import { describeError, isUnreachable, type Problem } from "../api/errors";
import type { DirListing } from "../api/types";
import { isPicksFile } from "../viewer/cryo";

interface Props {
  current: string | null;
  onOpen: (path: string) => void;
  /** Told what was thrown; the page says it to the user (api/errors.ts). */
  onError: (error: unknown) => void;
  /** Told which directory is listed (null: the list of roots). */
  onDirectory?: (path: string | null) => void;
  /** Lay a coordinate file (.star, .box, .cbox, .cs) over the image shown. Absent: such files
   *  cannot be used at the moment (no image, or a colour picture). */
  onPicks?: (path: string) => void;
  /** The coordinate file in use, if any. */
  picks?: string | null;
}

const PAGE = 500;
/** What a filter searches: the whole folder, read in pages of this size, up to this many names. */
const SEARCH_PAGE = 5000;
const SEARCH_MAX = 100_000;

function formatSize(bytes: number): string {
  const units = ["o", "Ko", "Mo", "Go", "To"];
  let v = bytes;
  let u = 0;
  while (v >= 1024 && u < units.length - 1) {
    v /= 1024;
    u++;
  }
  return `${v >= 100 || u === 0 ? v.toFixed(0) : v.toFixed(1)} ${units[u]}`;
}

/** Server-side file browser: roots, then directories. File names are rendered as text. */
export function FileBrowser({ current, onOpen, onError, onDirectory, onPicks, picks }: Props) {
  const [roots, setRoots] = useState<{ name: string; available: boolean }[] | null>(null);
  const [dir, setDir] = useState<string | null>(() => (current?.includes("/") ? current.replace(/\/[^/]*$/, "") : null));
  const [listing, setListing] = useState<DirListing | null>(null);
  const [filter, setFilter] = useState("");
  const [loading, setLoading] = useState(false);
  /** Why the list of a folder, or the list of data roots, could not be read just now (what
   *  is on screen is kept). One each: the answer to one request says nothing of the other. */
  const [failure, setFailure] = useState<Problem | null>(null);
  const [rootsFailure, setRootsFailure] = useState<Problem | null>(null);
  /** Counts the times the list was asked again (the refresh button, "Réessayer"). */
  const [asked, setAsked] = useState(0);
  const refresh = () => setAsked((n) => n + 1);
  const filteredDir = useRef<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    api
      .roots(controller.signal)
      .then((r) => {
        setRoots(r);
        setRootsFailure(null);
        const only = r.length === 1 ? r[0] : undefined;
        if (only?.available) setDir((d) => d ?? only.name);
      })
      .catch((e) => !isAbort(e) && setRootsFailure(describeError(e)));
    return () => controller.abort();
  }, [asked]);

  useEffect(() => {
    if (dir === null) {
      setListing(null);
      return;
    }
    const controller = new AbortController();
    setLoading(true);
    api
      .list(dir, 0, PAGE, controller.signal)
      .then((l) => {
        setListing(l);
        setFailure(null);
        // the filter is for one folder: kept when its list is read again, dropped in another
        if (filteredDir.current !== dir) setFilter("");
        filteredDir.current = dir;
      })
      .catch((e) => {
        if (isAbort(e)) return;
        if (isUnreachable(e) || describeError(e).retry) {
          // nothing answered: the folder is probably still there, the list on screen is kept
          setFailure(describeError(e));
          return;
        }
        // the folder is gone or closed to this account: say so, and show the one above
        onError(e);
        setFailure(null);
        setDir(dir.includes("/") ? dir.replace(/\/[^/]*$/, "") : null);
      })
      .finally(() => !controller.signal.aborted && setLoading(false));
    return () => controller.abort();
  }, [dir, onError, asked]);

  const listed = listing?.path ?? null;
  useEffect(() => onDirectory?.(dir === null ? null : listed), [onDirectory, dir, listed]);

  const more = () => {
    if (!listing || dir === null) return;
    api
      .list(dir, listing.entries.length, PAGE)
      .then((next) => setListing({ ...next, entries: [...listing.entries, ...next.entries], offset: 0 }))
      .catch((e) => onError(e));
  };

  // A filter is about the folder, not about the names already on screen: a session folder
  // holds thousands of files, shown 500 at a time. While a filter is typed, the rest is read.
  const filtering = filter.trim() !== "";
  const listedPath = listing?.path ?? null;
  const partial = listing !== null && listing.entries.length < Math.min(listing.total, SEARCH_MAX);
  useEffect(() => {
    if (!filtering || !partial || dir === null || !listing) return;
    const controller = new AbortController();
    (async () => {
      let entries = listing.entries;
      while (entries.length < Math.min(listing.total, SEARCH_MAX)) {
        const next = await api.list(dir, entries.length, SEARCH_PAGE, controller.signal);
        if (next.entries.length === 0) break; // the folder shrank meanwhile
        entries = [...entries, ...next.entries];
      }
      if (!controller.signal.aborted) setListing((l) => (l && l.path === listing.path ? { ...l, entries } : l));
    })().catch((e) => !isAbort(e) && setFailure(describeError(e)));
    return () => controller.abort();
    // the names already read are not a reason to start again
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filtering, partial, dir, listedPath]);

  const said = dir === null ? rootsFailure : (failure ?? (listing ? null : rootsFailure));
  const trouble = said && (
    <div className="hint warn" role="status" data-testid="browser-failure">
      {said.text} <button onClick={refresh} data-testid="browser-retry">Réessayer</button>
    </div>
  );

  if (dir === null || !listing) {
    return (
      <div className="browser" data-testid="browser">
        <div className="panel-title">Données</div>
        {trouble}
        {!said && (roots === null || dir !== null) && <div className="hint">Chargement…</div>}
        {roots?.length === 0 && <div className="hint">Aucun dossier de données n'est accessible.</div>}
        {roots?.map((r) => (
          <button key={r.name} className="row dir" disabled={!r.available} onClick={() => setDir(r.name)}>
            <span className="icon">▸</span>
            <span className="name">{r.name}</span>
            {!r.available && <span className="meta">indisponible</span>}
          </button>
        ))}
      </div>
    );
  }

  const needle = filter.trim().toLowerCase();
  const shown = needle ? listing.entries.filter((e) => e.name.toLowerCase().includes(needle)) : listing.entries;
  const up = listing.parent;
  // the folders above, each one click away; the end of a long path stays in view
  const parts = listing.path.split("/");
  const crumbs = parts.map((name, k) => ({ name, path: parts.slice(0, k + 1).join("/") }));
  return (
    <div className="browser" data-testid="browser">
      <nav className="crumbs" aria-label="Dossier affiché" title={listing.path} data-testid="crumbs">
        <span className="crumbs-in">
          <button className="crumb" onClick={() => setDir(null)} title="Les dossiers de données">Données</button>
          {crumbs.map((crumb, k) => (
            <span key={crumb.path}>
              <span className="crumb-sep" aria-hidden="true">›</span>
              {k === crumbs.length - 1 ? (
                <span className="crumb here" aria-current="location">{crumb.name}</span>
              ) : (
                <button className="crumb" onClick={() => setDir(crumb.path)}>{crumb.name}</button>
              )}
            </span>
          ))}
        </span>
      </nav>
      <div className="filter-row">
        <input
          className="filter"
          placeholder="Filtrer…"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          aria-label="Filtrer les fichiers"
          data-testid="filter-files"
        />
        <button className="refresh" onClick={refresh} disabled={loading} title="Relire le dossier (de nouveaux fichiers sont peut-être arrivés)"
          aria-label="Actualiser la liste" data-testid="browser-refresh">⟳</button>
      </div>
      {trouble}
      <div className="rows">
        <button className="row dir" onClick={() => setDir(up)}>
          <span className="icon">↑</span>
          <span className="name">{up === null ? "Dossiers de données" : ".."}</span>
        </button>
        {shown.map((e) =>
          e.kind === "dir" ? (
            <button key={e.path} className="row dir" onClick={() => setDir(e.path)}>
              <span className="icon">▸</span>
              <span className="name">{e.name}</span>
            </button>
          ) : onPicks && e.kind === "file" && !e.supported && isPicksFile(e.name) ? (
            <button
              key={e.path}
              className={`row file picks${e.path === picks ? " active" : ""}`}
              title="Superposer ces pointés à l'image affichée"
              onClick={() => onPicks(e.path)}
            >
              <span className="icon">◦</span>
              <span className="name">{e.name}</span>
              <span className="meta">{formatSize(e.size)}</span>
            </button>
          ) : (
            <button
              key={e.path}
              className={`row file${e.path === current ? " active" : ""}${e.supported ? "" : " unsupported"}`}
              disabled={!e.supported}
              title={e.kind === "broken" ? "lien cassé" : e.name}
              onClick={() => onOpen(e.path)}
            >
              <span className="icon">{e.kind === "broken" ? "✕" : "·"}</span>
              <span className="name">{e.name}</span>
              <span className="meta">{e.kind === "file" ? formatSize(e.size) : ""}</span>
            </button>
          ),
        )}
        {loading && shown.length === 0 && <div className="hint">Chargement…</div>}
        {needle && partial && !failure && (
          <div className="hint" data-testid="browser-searching">
            Recherche dans les {Math.min(listing.total, SEARCH_MAX).toLocaleString("fr-FR")} noms du dossier…
          </div>
        )}
        {!loading && shown.length === 0 && !(needle && partial) && (
          <div className="hint">{needle ? `Aucun nom ne contient « ${filter.trim()} ».` : "Ce dossier est vide."}</div>
        )}
        {needle && !partial && listing.total > SEARCH_MAX && (
          <div className="hint warn">Seuls les {SEARCH_MAX.toLocaleString("fr-FR")} premiers noms sont cherchés.</div>
        )}
        {!needle && listing.entries.length < listing.total && (
          <button className="row more" onClick={more}>
            Afficher la suite ({listing.total - listing.entries.length} restants)
          </button>
        )}
      </div>
    </div>
  );
}
