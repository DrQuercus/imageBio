/** What the page checks of a password before the server does, and what it says of a plain
 *  connection (built-in accounts, ADR 017). The server checks again: this only spares a trip. */

export const MIN_PASSWORD = 10;
export const MAX_PASSWORD = 256;

/** Why `password` (typed twice) cannot be the password of `name`, in French; null when it can. */
export function passwordProblem(name: string, password: string, again: string): string | null {
  const typed = password.normalize("NFKC");
  const length = [...typed].length;
  if (length < MIN_PASSWORD) return `Un mot de passe a au moins ${MIN_PASSWORD} caractères (une phrase courte convient très bien).`;
  if (length > MAX_PASSWORD) return `Un mot de passe a au plus ${MAX_PASSWORD} caractères.`;
  if (typed.toLowerCase() === name.trim().toLowerCase()) return "Le mot de passe ne peut pas être le nom du compte.";
  if (password !== again) return "Les deux saisies du mot de passe diffèrent.";
  return null;
}

/** Whether what is typed in this page travels unencrypted beyond this computer: plain http
 *  to a server that is not this computer itself. */
export function travelsInClear(location: { protocol: string; hostname: string }): boolean {
  if (location.protocol !== "http:") return false;
  const host = location.hostname.toLowerCase();
  return !(host === "localhost" || host === "[::1]" || host === "::1" || /^127(\.\d{1,3}){3}$/.test(host));
}
