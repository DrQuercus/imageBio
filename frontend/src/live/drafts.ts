/** Fields of a form that shows what the server holds and lets the user change it. The server's
 *  values arrive again and again (every summary of the session): they must fill the fields the
 *  user is not working in, and never the one being typed. */

import { useCallback, useEffect, useRef, useState } from "react";

/** `drafts` with the server's values in every field the user has not touched since they
 *  were last sent. */
export function mergeDrafts<K extends string>(drafts: Record<K, string>, server: Record<K, string>, touched: ReadonlySet<K>): Record<K, string> {
  const next = { ...drafts };
  let changed = false;
  for (const key of Object.keys(server) as K[]) {
    if (touched.has(key) || next[key] === server[key]) continue;
    next[key] = server[key];
    changed = true;
  }
  return changed ? next : drafts;
}

interface Drafts<K extends string> {
  drafts: Record<K, string>;
  /** The user typed in a field. */
  edit: (key: K, value: string) => void;
  /** The fields were sent to the server: from now on what it holds is theirs again, except
   *  for what the user types after this. */
  sent: () => void;
}

/** `server`: what the server holds, as the fields show it. `session`: changes when the form is
 *  about something else (another session): everything then comes from the server. */
export function useDrafts<K extends string>(server: Record<K, string>, session: unknown): Drafts<K> {
  const [drafts, setDrafts] = useState(server);
  const touched = useRef(new Set<K>());
  const held = JSON.stringify(server);
  useEffect(() => {
    touched.current.clear();
    setDrafts(server);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [session]);
  useEffect(() => {
    setDrafts((d) => mergeDrafts(d, server, touched.current));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [held]);
  const edit = useCallback((key: K, value: string) => {
    touched.current.add(key);
    setDrafts((d) => ({ ...d, [key]: value }));
  }, []);
  const sent = useCallback(() => touched.current.clear(), []);
  return { drafts, edit, sent };
}

interface Saved {
  /** True while the fields still hold what the server last took. */
  saved: boolean;
  /** The user changed a field: what is shown is no longer what was saved. */
  typed: () => void;
  /** Call when sending; call what it returns when the server has answered. An answer that
   *  arrives after the user typed again says nothing of what the fields hold now. */
  sending: () => () => void;
}

/** The "saved" note of a form. It is only true of what was sent: the answer to a save may
 *  arrive after the user went on typing (a slow server), and must not then say "saved" beside
 *  fields that were not. */
export function useSaved(): Saved {
  const [saved, setSaved] = useState(false);
  const edits = useRef(0);
  const typed = useCallback(() => {
    edits.current += 1;
    setSaved(false);
  }, []);
  const sending = useCallback(() => {
    const at = edits.current;
    return () => {
      if (edits.current === at) setSaved(true);
    };
  }, []);
  return { saved, typed, sending };
}
