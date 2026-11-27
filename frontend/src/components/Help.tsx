import { useEffect } from "react";

const GROUPS: { title: string; keys: [string, string][] }[] = [
  {
    title: "Naviguer",
    keys: [
      ["N ou Page ↓", "image suivante du dossier (réglages et vue gardés)"],
      ["B ou Page ↑", "image précédente du dossier"],
      ["← →", "frame ou coupe précédente, suivante"],
      ["Espace", "lecture et pause d'une pile"],
      ["G", "galerie de tous les plans d'une pile"],
    ],
  },
  {
    title: "Voir",
    keys: [
      ["Molette", "zoom autour du curseur"],
      ["Glisser", "déplacer l'image"],
      ["F ou 0", "ajuster à la fenêtre"],
      ["1", "1 pixel de l'image = 1 pixel de l'écran"],
      ["+ −", "zoom avant, arrière"],
      ["A", "contraste automatique"],
      ["I", "inverser"],
    ],
  },
  {
    title: "Mesurer et traiter",
    keys: [
      ["R", "règle : longueur en Å et profil d'intensité"],
      ["C", "cercle d'un diamètre donné autour du curseur"],
      ["P", "spectre de puissance"],
      ["L", "couper et rallumer les filtres"],
      ["Échap", "quitter la règle, fermer cette aide"],
      ["?", "cette aide"],
    ],
  },
];

/** The keys of the viewer and what the mouse does, on one page. */
export function Help({ onClose }: { onClose: () => void }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="modal" role="dialog" aria-modal="true" aria-label="Aide" data-testid="help" onClick={onClose}>
      <div className="modal-box help-box" onClick={(e) => e.stopPropagation()}>
        <div className="help-head">
          <strong>Raccourcis de la visionneuse</strong>
          <button onClick={onClose} aria-label="Fermer l'aide" data-testid="help-close">×</button>
        </div>
        <div className="help-groups">
          {GROUPS.map((group) => (
            <section key={group.title}>
              <div className="panel-title">{group.title}</div>
              <dl>
                {group.keys.map(([key, what]) => (
                  <div key={key} className="help-row">
                    <dt><kbd>{key}</kbd></dt>
                    <dd>{what}</dd>
                  </div>
                ))}
              </dl>
            </section>
          ))}
        </div>
        <p className="note">
          Les réglages (zoom, contraste, filtres, frame) sont dans l'adresse de la page : « Copier le lien » donne à quelqu'un d'autre
          exactement ce que vous voyez. Chaque panneau de droite se replie en cliquant son titre.
        </p>
      </div>
    </div>
  );
}
