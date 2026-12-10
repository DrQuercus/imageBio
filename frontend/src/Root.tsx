/** The modes of the application, chosen by the address: "#live=…" is the Live mode,
 *  "#settings" (or "#settings=<tab>") the settings page, anything else the viewer. Each mode
 *  keeps its own address while another is on screen. */

import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, isAbort, SESSION_EVENT } from "./api/client";
import { isUnreachable } from "./api/errors";
import type { SessionState } from "./api/types";
import { App } from "./App";
import { SignIn } from "./components/SignIn";
import { LiveView } from "./live/LiveView";
import { formatLiveLink, parseLiveLink } from "./live/store";
import { isSettingsTab, type SettingsTab, SettingsView } from "./settings/SettingsView";

const remembered: { viewer: string | null; live: string | null } = { viewer: null, live: null };

/** The tab of the settings page an address shows, or null for another mode. */
export function settingsTabOf(hash: string): SettingsTab | null {
  const match = /^#settings(?:=([a-z]+))?$/.exec(hash);
  if (!match) return null;
  return match[1] && isSettingsTab(match[1]) ? match[1] : "me";
}

/** In a mode where signing in is not imageBio's business, or when the server is too old to
 *  say: the application as it is. */
const NOT_OURS: SessionState = { auth_mode: "proxy", user: null, temporary: false, setup: false };
const ASK_AGAIN_MS = 3000;

/** With built-in accounts (ADR 017), nothing of the application is shown before somebody is
 *  signed in with a password of their own. A session that ends later (signed out, expired,
 *  closed by an administrator) brings the form back without a reload; so does a server that
 *  comes back after being away. */
export function Root() {
  const [session, setSession] = useState<SessionState | null>(null);
  const [away, setAway] = useState(false);
  const [epoch, setEpoch] = useState(0);
  const signedInAs = useRef<string | null>(null);

  const ask = useCallback((signal?: AbortSignal) => {
    api.session
      .state(signal)
      .then((state) => {
        setAway(false);
        const user = state.auth_mode === "accounts" && !state.temporary ? state.user : null;
        // somebody else, or the same person after a session that ended: the application
        // starts again from its address, with nothing of the previous session in memory
        if (user !== null && signedInAs.current !== user) setEpoch((n) => n + 1);
        signedInAs.current = user;
        setSession(state);
      })
      .catch((e) => {
        if (isAbort(e)) return;
        if (isUnreachable(e) || (e instanceof ApiError && e.status >= 500)) setAway(true);
        else setSession(NOT_OURS); // 404: a server that keeps no session; 401: not ours to ask
      });
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    ask(controller.signal);
    const onSession = () => ask();
    window.addEventListener(SESSION_EVENT, onSession);
    return () => {
      controller.abort();
      window.removeEventListener(SESSION_EVENT, onSession);
    };
  }, [ask]);

  useEffect(() => {
    if (!away) return;
    const timer = window.setInterval(() => ask(), ASK_AGAIN_MS);
    return () => window.clearInterval(timer);
  }, [away, ask]);

  const closed = session !== null && session.auth_mode === "accounts" && (session.user === null || session.temporary);
  if (session === null) {
    return (
      <div className="signin" data-testid="signin-wait">
        <p className="signin-note" role="status">
          {away ? "Le serveur ne répond pas. imageBio réessaie toutes les quelques secondes ; rien n'est à recharger." : ""}
        </p>
      </div>
    );
  }
  // what is typed in the form stays whatever the server says meanwhile: the form asks again itself
  if (closed) return <SignIn session={session} onSignedIn={() => ask()} />;
  return <Modes key={epoch} />;
}

function Modes() {
  const [hash, setHash] = useState(window.location.hash);
  useEffect(() => {
    const onHash = () => setHash(window.location.hash);
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const live = parseLiveLink(hash);
  const tab = settingsTabOf(hash);

  /** Leave the mode on screen, remembering its address so that coming back finds it. */
  const leave = useCallback(() => {
    const here = window.location.hash;
    if (settingsTabOf(here) !== null) return;
    if (parseLiveLink(here)) remembered.live = here;
    else remembered.viewer = here;
  }, []);

  const toLive = useCallback(() => {
    leave();
    window.location.hash = remembered.live ?? formatLiveLink(null);
  }, [leave]);

  const toViewer = useCallback(
    (path?: string) => {
      leave();
      window.location.hash = path ? `#path=${encodeURIComponent(path)}` : (remembered.viewer ?? "");
    },
    [leave],
  );

  const toSettings = useCallback(
    (next: SettingsTab = "me") => {
      leave();
      window.location.hash = next === "me" ? "#settings" : `#settings=${next}`;
    },
    [leave],
  );

  if (tab !== null) {
    return <SettingsView tab={tab} onTab={toSettings} onViewer={() => toViewer()} onLive={toLive} />;
  }
  return live ? (
    <LiveView dir={live.dir} onViewer={toViewer} onSettings={() => toSettings()} />
  ) : (
    <App onLive={toLive} onSettings={() => toSettings()} />
  );
}
