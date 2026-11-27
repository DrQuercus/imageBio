import { describe, expect, it } from "vitest";
import { readFolded } from "../src/components/Panel";
import { nextPollDelay, POLL_MAX_MS, POLL_MS } from "../src/live/store";

describe("panels that fold", () => {
  const storage = (values: Record<string, string>) => ({ getItem: (key: string) => values[key] ?? null });

  it("remembers what was left open or folded, and nothing else", () => {
    expect(readFolded("cryo", storage({ "imagebio.panel.cryo": "folded" }))).toBe(true);
    expect(readFolded("cryo", storage({ "imagebio.panel.cryo": "open" }))).toBe(false);
    expect(readFolded("cryo", storage({}))).toBeNull(); // never touched: the panel's own default
    expect(readFolded("cryo", storage({ "imagebio.panel.cryo": "<script>" }))).toBeNull();
    expect(readFolded("cryo", storage({ "imagebio.panel.info": "folded" }))).toBeNull();
  });

  it("does without a storage that is refused", () => {
    expect(readFolded("cryo", null)).toBeNull();
    const refused = { getItem: (): string => { throw new DOMException("denied", "SecurityError"); } };
    expect(readFolded("cryo", refused)).toBeNull();
  });
});

describe("the page that follows a session", () => {
  it("asks less and less often a server that does not answer, and never gives up", () => {
    expect(nextPollDelay(0)).toBe(POLL_MS);
    expect(nextPollDelay(1)).toBe(2 * POLL_MS);
    expect(nextPollDelay(2)).toBe(4 * POLL_MS);
    expect(nextPollDelay(4)).toBe(POLL_MAX_MS);
    expect(nextPollDelay(10_000)).toBe(POLL_MAX_MS);
    expect(nextPollDelay(-3)).toBe(POLL_MS);
  });
});
