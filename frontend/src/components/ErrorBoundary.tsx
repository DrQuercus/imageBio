import { Component, type ErrorInfo, type ReactNode } from "react";

interface Props {
  children: ReactNode;
}

interface State {
  failure: Error | null;
}

/** The last net: an error while drawing the page shows a message and a way out, where React
 *  would otherwise leave a blank page. The address still holds the view: reloading comes back
 *  to it. */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { failure: null };

  static getDerivedStateFromError(failure: Error): State {
    return { failure };
  }

  componentDidCatch(failure: Error, info: ErrorInfo): void {
    console.error("imageBio: the page failed to draw", failure, info.componentStack);
  }

  render(): ReactNode {
    const { failure } = this.state;
    if (!failure) return this.props.children;
    return (
      <div className="crash" role="alert" data-testid="crash">
        <h1>imageBio a rencontré une erreur d'affichage</h1>
        <p>Vos données ne sont pas touchées : la page ne fait que les lire. Rechargez-la pour reprendre où vous en étiez.</p>
        <p className="mono">{failure.message || String(failure)}</p>
        <div className="buttons">
          <button className="on" onClick={() => window.location.reload()} data-testid="crash-reload">Recharger la page</button>
          <button onClick={() => { window.location.hash = ""; window.location.reload(); }} data-testid="crash-home">Revenir à l'accueil</button>
        </div>
        <p className="note">Si l'erreur revient au même endroit, notez ce que vous faisiez et prévenez la personne qui administre imageBio.</p>
      </div>
    );
  }
}
