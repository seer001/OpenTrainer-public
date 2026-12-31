import type { ReactNode } from "react";

import { glossaryTermForLabel } from "../../utils/labels";
import { TermLink } from "./TermLink";

type MetricProps = {
  label: string;
  value: ReactNode;
  detail?: ReactNode;
  tone?: "neutral" | "positive" | "caution" | "danger";
  /** Glossary entry id. Defaults to whatever the label refers to; pass
   *  `null` for a label that happens to collide but means something else. */
  term?: string | null;
  /** Where the value sits against the athlete's own range, or its band. */
  context?: ReactNode;
};

export function Metric({ label, value, detail, tone = "neutral", term, context }: MetricProps) {
  const resolved = term === undefined ? glossaryTermForLabel(label) : term;
  return (
    <article className={`ui-metric ui-metric-${tone}`}>
      <span className="ui-label">
        {label}
        {resolved && <TermLink term={resolved} label={label} />}
      </span>
      <strong className="ui-metric-value">{value}</strong>
      {context && <span className="ui-metric-context">{context}</span>}
      {detail && <span className="ui-detail">{detail}</span>}
    </article>
  );
}
