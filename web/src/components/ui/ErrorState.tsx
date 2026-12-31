import { Button } from "./Button";

export function ErrorState({ title = "資料載入失敗", detail, onRetry }: { title?: string; detail?: string; onRetry?: () => void }) {
  return (
    <div className="ui-state ui-state-error" role="alert">
      <span className="ui-state-icon" aria-hidden="true">
        !
      </span>
      <h3>{title}</h3>
      {detail && <p>{detail}</p>}
      {onRetry && <Button onClick={onRetry}>再試一次</Button>}
    </div>
  );
}
