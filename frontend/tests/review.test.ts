import { describe, expect, it } from "vitest";
import { ApiError } from "../src/api/client";
import { describeError } from "../src/api/errors";
import { mergeDrafts } from "../src/live/drafts";
import { nearestPoint } from "../src/live/store";
import { thumbSize } from "../src/viewer/Gallery";

/** Regressions found by the independent review of the interface. */

describe("fields that follow the server", () => {
  const server = { fit: "6", ice: "", ring: "1.2" };

  it("takes the server's values everywhere the user is not typing", () => {
    const typed = { fit: "6", ice: "1.", ring: "" };
    // the thresholds just saved come back while the next one is being typed: it stays
    expect(mergeDrafts(typed, server, new Set(["ice"]))).toEqual({ fit: "6", ice: "1.", ring: "1.2" });
    // before: every field was rewritten, and what was being typed was lost
    expect(mergeDrafts(typed, server, new Set())).toEqual(server);
  });

  it("changes nothing when nothing differs", () => {
    const same = { ...server };
    expect(mergeDrafts(same, server, new Set())).toBe(same);
  });
});

describe("the point under the cursor on the map", () => {
  const xy: [number, number][] = [[10, 10], [100, 100], [104, 100], [300, 40]];

  it("is the nearest within reach, or none", () => {
    expect(nearestPoint(xy, 12, 9, 9)).toBe(0);
    expect(nearestPoint(xy, 101, 100, 9)).toBe(1);
    expect(nearestPoint(xy, 103.5, 100, 9)).toBe(2);
    expect(nearestPoint(xy, 102, 100, 9)).toBe(2); // as far from both: the one drawn on top
    expect(nearestPoint(xy, 200, 200, 9)).toBe(-1);
    expect(nearestPoint([], 0, 0, 9)).toBe(-1);
  });

  it("is the one drawn on top when several images were taken at one place", () => {
    const same: [number, number][] = [[50, 50], [50, 50], [50, 50]];
    const rank = (k: number) => [0, 2, 1][k]!; // the second is the rejected one, drawn last
    expect(nearestPoint(same, 51, 50, 9, rank)).toBe(1);
    expect(nearestPoint(same, 51, 50, 9)).toBe(2);
    // a nearer point wins over a higher one
    expect(nearestPoint([[50, 50], [56, 50]], 55, 50, 9, (k) => (k === 0 ? 5 : 0))).toBe(1);
  });
});

describe("small pictures of a gallery", () => {
  it("are asked in two sizes, whatever the size of the tiles", () => {
    const sizes = new Set<number>();
    for (let tile = 64; tile <= 256; tile += 16) sizes.add(thumbSize(tile));
    expect([...sizes].sort((a, b) => a - b)).toEqual([128, 256]);
    expect(thumbSize(128)).toBe(128);
    expect(thumbSize(144)).toBe(256); // never smaller than the tile it fills
  });
});

describe("an answer that is not the application's", () => {
  it("is said for what it is, and offers to reload", () => {
    const problem = describeError(new ApiError(200, "unexpected_answer", "the answer is not the application's"));
    expect(problem.reload).toBe(true);
    expect(problem.text).toContain("ne vient pas d'imageBio");
    expect(problem.text).not.toMatch(/token|JSON|DOCTYPE/);
  });
});
