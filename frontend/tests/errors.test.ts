import { describe, expect, it } from "vitest";
import { ApiError } from "../src/api/client";
import { describeError, errorText, isUnreachable } from "../src/api/errors";

describe("errors said to the user", () => {
  it("says in French what the server refused, with the name it gave", () => {
    expect(errorText(new ApiError(404, "not_found", "not found: demo/missing.mrc"))).toBe(
      "Introuvable : « demo/missing.mrc » n'existe plus (déplacé, renommé ou supprimé).",
    );
    expect(errorText(new ApiError(415, "unsupported_format", "no reader for notes.txt"))).toBe("« notes.txt » n'est pas une image qu'imageBio sait lire.");
    expect(errorText(new ApiError(403, "access_denied", "access denied"))).toContain("votre compte n'ouvre pas ce dossier");
    expect(errorText(new ApiError(404, "not_found", "no such watch"))).toContain("n'est plus suivie");
    expect(errorText(new ApiError(404, "not_found", "data root 'krios' is not available"))).toContain("« krios » est indisponible");
    // a code alone, without a sentence that is known
    expect(errorText(new ApiError(404, "not_found", "something new"))).toContain("Introuvable");
    expect(errorText(new ApiError(403, "something_else", "nope"))).toContain("Accès refusé");
  });

  it("keeps the reason the server gives when the code does not say it", () => {
    const refused = describeError(new ApiError(400, "invalid_request", "a low-pass filter needs a pixel size"));
    expect(refused.text).toBe("Demande refusée : a low-pass filter needs a pixel size");
    expect(refused.retry).toBe(false);
    const corrupt = describeError(new ApiError(422, "corrupt_file", "truncated: 12 of 64 bytes"));
    expect(corrupt.text).toContain("illisible ou incomplet");
    expect(corrupt.text).toContain("truncated: 12 of 64 bytes");
  });

  it("tells a session that ended from a server that is away", () => {
    const expired = describeError(new ApiError(401, "authentication_required", "authentication required"));
    expect(expired.reload).toBe(true);
    expect(expired.text).toContain("rechargez la page");
    for (const away of [new TypeError("Failed to fetch"), new TypeError("NetworkError when attempting to fetch resource."), new ApiError(502, "http_error", "HTTP 502")]) {
      const problem = describeError(away);
      expect(problem.retry).toBe(true);
      expect(problem.text).not.toMatch(/fetch|HTTP/);
      expect(isUnreachable(away)).toBe(true);
    }
    expect(isUnreachable(new ApiError(404, "not_found", "x"))).toBe(false);
    expect(isUnreachable(new DOMException("cancelled", "AbortError"))).toBe(false);
    expect(describeError(new ApiError(500, "internal_error", "internal error")).retry).toBe(true);
  });

  it("says something for anything thrown", () => {
    expect(errorText(new Error("WebGL2 n'est pas disponible dans ce navigateur"))).toBe("WebGL2 n'est pas disponible dans ce navigateur");
    expect(errorText("texte")).toBe("texte");
  });
});
