import { type ReactNode, useCallback, useState } from "react";

const PREFIX = "imagebio.panel.";

/** Whether a panel was left open or folded, kept by the browser from one visit to the next.
 *  Storage can be refused (private browsing, a full quota): the choice then lasts the page. */
export function readFolded(id: string, storage: Pick<Storage, "getItem"> | null = safeStorage()): boolean | null {
  try {
    const value = storage?.getItem(PREFIX + id);
    return value === "open" ? false : value === "folded" ? true : null;
  } catch {
    return null;
  }
}

function safeStorage(): Storage | null {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

interface Props {
  /** Name of the panel for its test ids and its remembered state: unique in the application. */
  id: string;
  title: string;
  /** Folded the first time (the panels one sets once and forgets). */
  folded?: boolean;
  /** Shown next to the title while the panel is folded: what it holds, in a few words. */
  summary?: ReactNode;
  className?: string;
  children: ReactNode;
}

/** A panel of a side column that folds under its title, so that a column holds on a screen.
 *  What is folded is not rendered: it asks the server for nothing. */
export function Panel({ id, title, folded = false, summary, className, children }: Props) {
  const [closed, setClosed] = useState(() => readFolded(id) ?? folded);
  const toggle = useCallback(() => {
    setClosed((was) => {
      try {
        safeStorage()?.setItem(PREFIX + id, was ? "open" : "folded");
      } catch {
        // not remembered: no harm
      }
      return !was;
    });
  }, [id]);
  return (
    <section className={`panel${className ? ` ${className}` : ""}${closed ? " folded" : ""}`} data-testid={id}>
      <button type="button" className="panel-title fold" aria-expanded={!closed} onClick={toggle} data-testid={`${id}-fold`}
        title={closed ? "Déplier" : "Replier"}>
        <span className="chevron" aria-hidden="true">{closed ? "▸" : "▾"}</span>
        <span className="panel-name">{title}</span>
        {closed && summary != null && <span className="panel-summary">{summary}</span>}
      </button>
      {!closed && children}
    </section>
  );
}
