/** What went wrong, said to the person in front of the screen: in French, with what to do
 *  next. The server answers a stable code and a sentence in English; the code decides what is
 *  said here, and the server's sentence is kept as a detail when it says more than the code. */

import { ApiError, isAbort } from "./client";

export interface Problem {
  /** One sentence for the user. */
  text: string;
  /** What the server said, when it adds something (a reason, a limit); never a path of the server. */
  detail?: string;
  /** The same request may succeed later without anything being changed. */
  retry: boolean;
  /** The session with the server is over: only reloading the page signs in again. */
  reload: boolean;
}

/** Codes whose French sentence says everything: the server's words add nothing. */
const PLAIN: Record<string, string> = {
  not_found: "Introuvable : ce fichier ou ce dossier n'existe plus (déplacé, renommé ou supprimé).",
  access_denied: "Accès refusé : votre compte n'ouvre pas ce dossier.",
  unsupported_format: "Ce fichier n'est pas une image qu'imageBio sait lire.",
  authentication_required: "Votre session a expiré : rechargez la page pour vous reconnecter.",
  forbidden_host: "Cette adresse n'est pas celle sous laquelle le serveur est configuré : utilisez l'adresse habituelle d'imageBio.",
  cross_site_request: "Demande refusée : elle ne vient pas de cette page. Rechargez la page et recommencez.",
  read_only_key: "Une clé personnelle ne fait que lire.",
  sign_in_required: "Votre session est terminée : reconnectez-vous.",
  password_change_required: "Choisissez d'abord votre propre mot de passe.",
  accounts_unavailable: "Les comptes ne sont pas lisibles pour l'instant sur le serveur. Réessayez dans un instant.",
  internal_error: "Le serveur a rencontré une erreur. Réessayez ; si elle revient, prévenez la personne qui administre imageBio.",
};

/** Codes whose reason is in the server's sentence: it is shown after these words. */
const WITH_DETAIL: Record<string, string> = {
  invalid_request: "Demande refusée",
  conflict: "Impossible pour l'instant",
  corrupt_file: "Fichier illisible ou incomplet (peut-être encore en cours d'écriture)",
  payload_too_large: "Envoi trop volumineux",
  alert_not_delivered: "L'alerte n'a pas pu être envoyée",
  report_not_written: "Le rapport n'a pas pu être écrit",
  keys_unavailable: "Les clés ne sont pas lisibles pour l'instant",
};

/** Sentences of the server that name what is missing or refused: said again in French with the
 *  name they carry (a file name, never a path of the server). */
const SENTENCES: [RegExp, (found: RegExpExecArray) => string][] = [
  [/^wrong name or password$/, () => "Nom ou mot de passe incorrect."],
  [/^wrong password$/, () => "Mot de passe actuel incorrect."],
  [/^too many attempts/, () => "Trop d'essais : attendez quelques minutes avant de réessayer."],
  [/^the server is checking many passwords/, () => "Le serveur vérifie beaucoup de mots de passe en ce moment : réessayez dans un instant."],
  [/^a password has (\d+) to (\d+) characters$/, (m) => `Un mot de passe a entre ${m[1]} et ${m[2]} caractères.`],
  [/^a password is not the name$/, () => "Le mot de passe ne peut pas être le nom du compte."],
  [/^a password is one line of text$|^passwords are text$|^a name and a password are text$/, () => "Un nom et un mot de passe sont du texte, sur une ligne."],
  [/^the new password is the current one$/, () => "Le nouveau mot de passe est le même que l'actuel."],
  [/^a name has 1 to 64|^an account is named in lower-case/, () => "Un nom de compte : 1 à 64 caractères parmi les lettres minuscules, les chiffres et . _ - @, en commençant par une lettre ou un chiffre."],
  [/^an administrator named in the configuration file/, () => "Ce compte est administrateur par le fichier de configuration : son mot de passe se donne en ligne de commande sur le serveur (imagebio account set)."],
  [/^one's own password is changed with the current one$/, () => "Votre propre mot de passe se change dans « Mon compte », avec le mot de passe actuel."],
  [/^an administrator does not remove their own account$/, () => "On ne supprime pas son propre compte."],
  [/^no such account$/, () => "Ce compte n'existe plus."],
  [/^this server keeps no password/, () => "Ce serveur ne tient pas de comptes : la connexion se fait ailleurs."],
  [/^(?:file )?not found: invalid file name$/, () => "Introuvable : ce nom de fichier n'est pas valide."],
  [/^(?:file )?not found: (.+)$/s, (m) => `Introuvable : « ${m[1]} » n'existe plus (déplacé, renommé ou supprimé).`],
  [/^no such file$/, () => "Introuvable : ce fichier n'existe pas."],
  [/^no such watch$/, () => "Cette session n'est plus suivie : choisissez-la de nouveau dans la liste."],
  [/^the watched directory is no longer there$/, () => "Le dossier surveillé n'existe plus, ou ne vous est plus ouvert."],
  [/^no such report$|^the files of this report are gone$/, () => "Ce rapport n'existe plus."],
  [/^no such key$/, () => "Cette clé n'existe plus."],
  [/^data root '(.+)' is not available$/s, (m) => `Le dossier de données « ${m[1]} » est indisponible (montage absent ?).`],
  [/^permission denied: (.+)$/s, (m) => `Le serveur n'a pas le droit de lire « ${m[1]} ».`],
  [/^this page is for the administrators of the server$/, () => "Cette page est réservée aux administrateurs."],
  [/^no reader for (.+)$/s, (m) => `« ${m[1]} » n'est pas une image qu'imageBio sait lire.`],
  [/^(.+) is a directory$/s, (m) => `« ${m[1]} » est un dossier, pas une image.`],
];

const UNREACHABLE = "Le serveur ne répond pas. Vérifiez le réseau ; imageBio réessaie dès que possible.";

export function describeError(error: unknown): Problem {
  if (error instanceof ApiError) {
    const { status, code, message } = error;
    // built-in accounts: the page shows its own sign-in form, nothing is to be reloaded
    if (code === "sign_in_required") return { text: PLAIN.sign_in_required!, retry: false, reload: false };
    if (code === "bad_credentials") {
      return { text: /^wrong password$/.test(message) ? "Mot de passe actuel incorrect." : "Nom ou mot de passe incorrect.", retry: false, reload: false };
    }
    if (code === "too_many_attempts") {
      const busy = /^the server is checking/.test(message);
      return {
        text: busy ? "Le serveur vérifie beaucoup de mots de passe en ce moment : réessayez dans un instant." : "Trop d'essais : attendez quelques minutes avant de réessayer.",
        retry: true,
        reload: false,
      };
    }
    if (status === 401) return { text: PLAIN.authentication_required!, retry: false, reload: true };
    if (code === "unexpected_answer") {
      return {
        text: "La réponse ne vient pas d'imageBio mais d'une autre page (connexion, maintenance, portail du réseau). Rechargez la page pour vous reconnecter.",
        retry: false,
        reload: true,
      };
    }
    if (status === 502 || status === 503 || status === 504) {
      return { text: "Le serveur est momentanément indisponible (redémarrage ou surcharge). Réessayez dans un instant.", retry: true, reload: false };
    }
    for (const [pattern, say] of SENTENCES) {
      const found = pattern.exec(message);
      if (found) return { text: say(found), retry: false, reload: false };
    }
    const plain = PLAIN[code];
    if (plain) return { text: plain, retry: status >= 500, reload: false };
    const prefix = WITH_DETAIL[code];
    if (prefix) return { text: `${prefix} : ${message}`, detail: message, retry: status >= 500 || code === "conflict", reload: false };
    if (status === 403) return { text: PLAIN.access_denied!, retry: false, reload: false };
    if (status === 404) return { text: PLAIN.not_found!, retry: false, reload: false };
    if (status >= 500) return { text: PLAIN.internal_error!, retry: true, reload: false };
    return { text: `Demande refusée (${status}) : ${message}`, detail: message, retry: false, reload: false };
  }
  // fetch() rejects with a TypeError when no answer came at all: server down, network cut,
  // proxy closed; its message differs with each browser and says nothing to a user
  if (error instanceof TypeError) return { text: UNREACHABLE, retry: true, reload: false };
  if (error instanceof Error) return { text: error.message, retry: false, reload: false };
  return { text: String(error), retry: false, reload: false };
}

/** The sentence alone, for the places that show one line. */
export function errorText(error: unknown): string {
  return describeError(error).text;
}

/** Whether nothing answered (as opposed to the server answering "no"). */
export function isUnreachable(error: unknown): boolean {
  if (isAbort(error)) return false;
  if (error instanceof ApiError) return error.status === 502 || error.status === 503 || error.status === 504;
  return error instanceof TypeError;
}
