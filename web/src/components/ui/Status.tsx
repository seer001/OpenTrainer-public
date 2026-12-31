import type { ReactNode } from "react";

type StatusProps = {
  kind: "positive" | "caution" | "danger" | "unknown";
  label: string;
  detail?: ReactNode;
};

const icons = { positive: "✓", caution: "!", danger: "×", unknown: "?" } as const;

export function Status({ kind, label, detail }: StatusProps) {
  return (
    <div className={`ui-status ui-status-${kind}`} role="status">
      <span className="ui-status-icon" aria-hidden="true">
        {icons[kind]}
      </span>
      <span>
        <strong>{label}</strong>
        {detail && <span className="ui-detail">{detail}</span>}
      </span>
    </div>
  );
}
