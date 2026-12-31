import type { ReactNode } from "react";

/**
 * A horizontally scrollable wrapper that a keyboard can actually reach.
 *
 * A `div` with `overflow-x: auto` scrolls with a pointer and with nothing
 * else: without a tabindex it never receives focus, so arrow keys never reach
 * it and the columns past the fold are unreachable. axe reports this as
 * `scrollable-region-focusable`, and it only started reporting it here once
 * the page-width fixes let these containers genuinely scroll — before that
 * they simply overflowed and were clipped, which was worse and silent.
 *
 * No `role="region"`: an unnamed landmark is its own violation, and the table
 * inside already carries a `<caption>`.
 */
export function TableScroll({
  children,
  className = "ui-table-scroll",
  label,
}: {
  children: ReactNode;
  className?: string;
  label?: string;
}) {
  return (
    <div aria-label={label} className={className} tabIndex={0}>
      {children}
    </div>
  );
}
