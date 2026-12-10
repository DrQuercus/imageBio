/** Who is signed in, at the end of the top bar; with built-in accounts, the way out. */

import { api, SESSION_EVENT } from "../api/client";
import type { Me } from "../api/types";

export function signOut(): void {
  // whatever the answer, the page asks the server who is signed in and shows what follows
  api.session
    .signOut()
    .catch(() => undefined)
    .then(() => window.dispatchEvent(new Event(SESSION_EVENT)));
}

export function UserMenu({ me }: { me: Me | null }) {
  if (!me || me.auth_mode === "none") return null;
  return (
    <>
      <span className="user" data-testid="user-name">{me.user}</span>
      {me.auth_mode === "accounts" && (
        <button className="small" onClick={signOut} data-testid="sign-out" title="Fermer cette session">Se déconnecter</button>
      )}
    </>
  );
}
