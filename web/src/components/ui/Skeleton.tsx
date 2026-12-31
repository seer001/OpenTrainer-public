export function Skeleton({ width = "100%", height = "1rem", className = "" }: { width?: string; height?: string; className?: string }) {
  return <span className={`ui-skeleton ${className}`.trim()} style={{ width, height }} aria-hidden="true" />;
}
