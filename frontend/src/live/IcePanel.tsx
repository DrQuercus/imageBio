import { useState } from "react";
import { api } from "../api/client";
import type { IceReference } from "../api/types";
import { parseThreshold } from "./store";
import { Panel } from "../components/Panel";
import { useDrafts } from "./drafts";

interface Props {
  watchId: number;
  ice: IceReference;
  /** Told what was thrown; the page says it to the user (api/errors.ts). */
  onError: (error: unknown) => void;
}

/** What turns mean counts into an ice thickness: the counts of an empty hole (read in the
 *  tooltip of a tile taken in one) and the mean free path of the microscope. Without them the
 *  ice is given relative to the brightest images of the session. */
export function IcePanel({ watchId, ice, onError }: Props) {
  // the fields follow what the server holds, except those being typed in (see drafts.ts)
  const { drafts, edit, sent } = useDrafts<"i0" | "mfp">({ i0: ice.i0?.toString() ?? "", mfp: ice.mfp_own?.toString() ?? "" }, watchId);
  const { i0, mfp } = drafts;
  const [saved, setSaved] = useState(false);

  const parsedI0 = parseThreshold(i0, 1e-6, 1e12);
  const parsedMfp = parseThreshold(mfp, 50, 5000);
  const valid = parsedI0 !== undefined && parsedMfp !== undefined;
  const save = () => {
    if (!valid) return;
    sent();
    api.live
      .setIce(watchId, parsedI0, parsedMfp)
      .then(() => setSaved(true))
      .catch((e) => onError(e));
  };

  return (
    <Panel id="ice" title="Glace" folded summary={ice.calibrated ? "épaisseur en nm" : ice.i0 ? "référence saisie" : "relative à la session"}>
      <label className={`threshold${parsedI0 === undefined ? " invalid" : ""}`} title="Coups moyens d'une image prise dans un trou vide (info-bulle d'une tuile). Vide : les images les plus claires de la session servent de référence.">
        <span>Trou vide (I₀)</span>
        <input inputMode="decimal" value={i0} placeholder={ice.session ? ice.session.toFixed(1) : "—"} aria-label="Coups moyens d'un trou vide" data-testid="ice-i0"
          onChange={(e) => { setSaved(false); edit("i0", e.target.value); }} />
        <span>coups</span>
      </label>
      <label className={`threshold${parsedMfp === undefined ? " invalid" : ""}`} title="Libre parcours moyen des électrons dans la glace pour ce microscope et ce diaphragme (300 à 400 nm en général). Vide : valeur du serveur, sinon glace relative.">
        <span>Libre parcours</span>
        <input inputMode="decimal" value={mfp} placeholder={ice.mfp_nm ? String(ice.mfp_nm) : "—"} aria-label="Libre parcours moyen (nm)" data-testid="ice-mfp"
          onChange={(e) => { setSaved(false); edit("mfp", e.target.value); }} />
        <span>nm</span>
      </label>
      <div className="buttons">
        <button onClick={save} disabled={!valid} data-testid="ice-save">Enregistrer</button>
        {saved && <span className="note" data-testid="ice-saved">enregistré</span>}
      </div>
      <div className="note" data-testid="ice-mode">
        {ice.calibrated ? "Épaisseur absolue : comparée au trou vide." : "Glace relative aux images les plus claires de la session."}
      </div>
    </Panel>
  );
}
