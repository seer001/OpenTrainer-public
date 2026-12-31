import type { ReactNode } from "react";

import { reasonLabel, reasonRemedy } from "../../utils/labels";

type InsufficientDataProps = {
  /** What could not be shown, e.g. "恢復資料不足". */
  title: string;
  /** Reason codes as the API reported them. Unknown codes are shown verbatim. */
  reasons?: ReadonlyArray<string | null | undefined>;
  /** Shown when the API gave no reason at all. */
  fallback?: ReactNode;
  action?: ReactNode;
};

/**
 * An empty panel that says which data is missing, and what would supply it.
 *
 * "資料不足" on its own reads as a stuck interface. The API already reports a
 * reason for every missing analysis value, so the reason is always shown here,
 * along with the one thing a person can do about it — wait for a sync, widen
 * the window, rebuild, or accept that the device never recorded the field.
 * Several codes usually share one remedy, so remedies are de-duplicated rather
 * than repeated once per reason.
 */
export function InsufficientData({ title, reasons, fallback, action }: InsufficientDataProps) {
  const codes = (reasons ?? []).filter(
    (reason): reason is string => typeof reason === "string" && reason.length > 0,
  );
  const labels = codes.map((code) => reasonLabel(code) ?? code);
  const remedies = [...new Set(codes.map(reasonRemedy).filter((text): text is string => Boolean(text)))];

  return (
    <div className="ui-state" data-state="empty">
      <span className="ui-state-icon" aria-hidden="true">
        ∅
      </span>
      <h3>{title}</h3>
      {labels.length ? (
        // "原因：" rather than "缺少："; several reason labels already begin with
        // 缺少, and "缺少：缺少 HRV" reads like a stutter.
        <p className="ui-state-reasons">{`原因：${labels.join("、")}`}</p>
      ) : (
        fallback && <p>{fallback}</p>
      )}
      {remedies.map((remedy) => (
        <p className="ui-state-remedy" key={remedy}>
          {remedy}
        </p>
      ))}
      {action}
    </div>
  );
}
