import { describe, expect, it } from "vitest";
import { ApiError } from "../src/api/client";
import { describeError, errorText } from "../src/api/errors";
import { passwordProblem, travelsInClear } from "../src/state/passwords";

describe("a password, before it is sent", () => {
  it("is refused for what the server would refuse, in French", () => {
    expect(passwordProblem("alice", "short", "short")).toContain("au moins 10 caractères");
    expect(passwordProblem("alice", "x".repeat(257), "x".repeat(257))).toContain("au plus 256");
    expect(passwordProblem("alice-the-first", "Alice-The-First", "Alice-The-First")).toContain("nom du compte");
    expect(passwordProblem("alice", "correct horse battery", "correct horse batterx")).toContain("diffèrent");
    expect(passwordProblem("alice", "correct horse battery", "correct horse battery")).toBeNull();
  });

  it("counts characters, not bytes nor UTF-16 units", () => {
    expect(passwordProblem("alice", "éééééééééé", "éééééééééé")).toBeNull(); // ten characters
    expect(passwordProblem("alice", "😀😀😀😀😀", "😀😀😀😀😀")).toContain("au moins 10"); // five, though ten units
  });
});

describe("what travels in clear", () => {
  it("is plain http to another computer, and nothing else", () => {
    expect(travelsInClear({ protocol: "http:", hostname: "imagebio.lab" })).toBe(true);
    expect(travelsInClear({ protocol: "http:", hostname: "192.168.1.20" })).toBe(true);
    expect(travelsInClear({ protocol: "https:", hostname: "imagebio.lab" })).toBe(false);
    for (const hostname of ["localhost", "127.0.0.1", "127.8.9.1", "[::1]"]) {
      expect(travelsInClear({ protocol: "http:", hostname })).toBe(false);
    }
    expect(travelsInClear({ protocol: "http:", hostname: "127.0.0.1.evil.example" })).toBe(true);
  });
});

describe("what signing in can answer", () => {
  it("is said in French, and never asks for a reload: the page has its own form", () => {
    const wrong = describeError(new ApiError(401, "bad_credentials", "wrong name or password"));
    expect(wrong).toEqual({ text: "Nom ou mot de passe incorrect.", retry: false, reload: false });
    expect(errorText(new ApiError(401, "bad_credentials", "wrong password"))).toBe("Mot de passe actuel incorrect.");
    const over = describeError(new ApiError(401, "sign_in_required", "sign in first"));
    expect(over.reload).toBe(false);
    expect(over.text).toContain("reconnectez-vous");
    const many = describeError(new ApiError(429, "too_many_attempts", "too many attempts: try again later"));
    expect(many.text).toContain("Trop d'essais");
    expect(many.retry).toBe(true);
    expect(errorText(new ApiError(429, "too_many_attempts", "the server is checking many passwords: try again in a moment"))).toContain("dans un instant");
    expect(errorText(new ApiError(403, "password_change_required", "choose a password of your own first"))).toContain("propre mot de passe");
    expect(describeError(new ApiError(503, "accounts_unavailable", "the accounts cannot be read just now")).retry).toBe(true);
    // the proxy mode keeps its own sentence
    expect(describeError(new ApiError(401, "authentication_required", "authentication required")).reload).toBe(true);
  });

  it("says what an administrator is refused without the server's English alone", () => {
    for (const [message, said] of [
      ["a password has 10 to 256 characters", "entre 10 et 256 caractères"],
      ["a password is not the name", "nom du compte"],
      ["the new password is the current one", "le même que l'actuel"],
      ["a name has 1 to 64 lower-case letters, digits, '.', '_', '-' or '@', and starts with a letter or a digit", "lettres minuscules"],
      ["one's own password is changed with the current one", "Mon compte"],
      ["an administrator does not remove their own account", "son propre compte"],
    ] as const) {
      expect(errorText(new ApiError(400, "invalid_request", message))).toContain(said);
    }
    expect(errorText(new ApiError(403, "access_denied", "an administrator named in the configuration file gets a password on the command line"))).toContain("imagebio account set");
    expect(errorText(new ApiError(404, "not_found", "no such account"))).toBe("Ce compte n'existe plus.");
  });
});
