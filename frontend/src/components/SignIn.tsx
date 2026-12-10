/** The sign-in page of the built-in accounts (ADR 017): a name and a password, then, when the
 *  password was given by an administrator, the choice of one's own.
 *
 *  Nothing moves when a message appears: its room is always kept. */

import { type FormEvent, useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import { errorText } from "../api/errors";
import type { SessionState } from "../api/types";
import { passwordProblem, travelsInClear } from "../state/passwords";

interface Props {
  /** What the server said of the session when the page asked. */
  session: SessionState;
  /** Signed in, with a password of one's own. */
  onSignedIn: () => void;
}

export function SignIn({ session, onSignedIn }: Props) {
  // a page reloaded half-way: signed in already, with a password still to choose
  const half = session.user !== null && session.temporary;
  const [step, setStep] = useState<"sign-in" | "choose">(half ? "choose" : "sign-in");
  const [name, setName] = useState(session.user ?? "");
  const [password, setPassword] = useState("");
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const first = useRef<HTMLInputElement>(null);
  useEffect(() => first.current?.focus(), [step]);

  const fail = (e: unknown) => {
    setProblem(errorText(e));
    setBusy(false);
  };

  const signIn = (event: FormEvent) => {
    event.preventDefault();
    if (busy || !name.trim() || !password) return;
    setBusy(true);
    setProblem(null);
    api.session
      .signIn(name.trim(), password)
      .then((made) => {
        setBusy(false);
        setName(made.user);
        if (made.temporary) setStep("choose");
        else onSignedIn();
      })
      .catch(fail);
  };

  const choose = (event: FormEvent) => {
    event.preventDefault();
    if (busy) return;
    const refused = passwordProblem(name, next, again);
    if (refused !== null) return setProblem(refused);
    if (next === password) return setProblem("Choisissez un mot de passe différent de celui qu'on vous a donné.");
    setBusy(true);
    setProblem(null);
    api.session.changePassword(password, next).then(onSignedIn).catch(fail);
  };

  const startOver = () => {
    setBusy(true);
    api.session
      .signOut()
      .catch(() => undefined)
      .then(() => {
        setBusy(false);
        setStep("sign-in");
        setPassword("");
        setNext("");
        setAgain("");
        setProblem(null);
      });
  };

  return (
    <div className="signin" data-testid="signin">
      <main className="signin-card">
        <h1 className="signin-logo">imageBio</h1>
        {step === "sign-in" ? (
          <form onSubmit={signIn} data-testid="signin-form">
            <p className="signin-lead">Connectez-vous pour ouvrir vos images.</p>
            <label className="signin-field">
              <span>Nom de compte</span>
              <input ref={first} value={name} onChange={(e) => setName(e.target.value)} autoComplete="username" autoCapitalize="none" spellCheck={false} data-testid="signin-name" />
            </label>
            <label className="signin-field">
              <span>Mot de passe</span>
              <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" data-testid="signin-password" />
            </label>
            <div className="signin-problem" role="alert" data-testid="signin-problem">{problem}</div>
            <button type="submit" className="signin-submit" disabled={busy || !name.trim() || !password} data-testid="signin-submit">
              {busy ? "Connexion…" : "Se connecter"}
            </button>
            {session.setup && (
              <p className="signin-note warn" data-testid="signin-setup">
                Aucun compte n'existe encore sur ce serveur. La personne qui l'administre crée le premier en ligne de
                commande : <span className="mono">imagebio account set NOM --admin --config …</span>
              </p>
            )}
          </form>
        ) : (
          <form onSubmit={choose} data-testid="signin-choose">
            <p className="signin-lead">
              Bonjour <span className="mono">{name}</span>. Le mot de passe qu'on vous a donné est provisoire : choisissez
              le vôtre pour continuer.
            </p>
            {half && (
              <label className="signin-field">
                <span>Mot de passe provisoire</span>
                <input ref={first} type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" data-testid="signin-current" />
              </label>
            )}
            <label className="signin-field">
              <span>Nouveau mot de passe <span className="signin-hint">10 caractères au moins</span></span>
              <input ref={half ? undefined : first} type="password" value={next} onChange={(e) => setNext(e.target.value)} autoComplete="new-password" data-testid="signin-new" />
            </label>
            <label className="signin-field">
              <span>Encore une fois</span>
              <input type="password" value={again} onChange={(e) => setAgain(e.target.value)} autoComplete="new-password" data-testid="signin-again" />
            </label>
            <div className="signin-problem" role="alert" data-testid="signin-problem">{problem}</div>
            <button type="submit" className="signin-submit" disabled={busy || !password || !next || !again} data-testid="signin-choose-submit">
              {busy ? "Enregistrement…" : "Choisir ce mot de passe"}
            </button>
            <button type="button" className="signin-other" onClick={startOver} disabled={busy} data-testid="signin-other">
              Se connecter avec un autre compte
            </button>
          </form>
        )}
        <p className="signin-note" data-testid="signin-foot">
          {travelsInClear(window.location)
            ? "Connexion non chiffrée (http) : le mot de passe circule en clair sur le réseau du laboratoire. N'utilisez pas ici un mot de passe qui sert ailleurs."
            : "Mot de passe oublié ? Un administrateur d'imageBio vous en donne un provisoire."}
        </p>
      </main>
    </div>
  );
}
