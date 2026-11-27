import type { Problem } from "../api/errors";

interface Props {
  problem: Problem | null;
  onClose: () => void;
  /** Do again what failed (shown when it may succeed without anything being changed). */
  onRetry?: () => void;
}

/** What went wrong, over the page: one sentence, and what can be done about it. */
export function ErrorBanner({ problem, onClose, onRetry }: Props) {
  if (!problem) return null;
  return (
    <div className="error" role="alert" data-testid="error">
      <span>{problem.text}</span>
      {problem.reload && (
        <button className="act" onClick={() => window.location.reload()} data-testid="error-reload">Recharger</button>
      )}
      {problem.retry && onRetry && (
        <button className="act" onClick={onRetry} data-testid="error-retry">Réessayer</button>
      )}
      <button className="close" onClick={onClose} aria-label="Fermer">×</button>
    </div>
  );
}
