import type { ReactNode } from "react";

/** A bordered terminal pane with a compact title row. */
export function Panel({
  title,
  aside,
  children,
  className = "",
  bodyClassName = "",
  testId,
}: {
  title: ReactNode;
  aside?: ReactNode;
  children: ReactNode;
  className?: string;
  bodyClassName?: string;
  testId?: string;
}) {
  return (
    <section
      data-testid={testId}
      className={`flex min-h-0 min-w-0 flex-col border border-line bg-panel ${className}`}
    >
      <header className="flex h-7 shrink-0 items-center justify-between gap-2 border-b border-line px-2.5">
        <h2 className="truncate text-[12px] font-medium text-dim">{title}</h2>
        {aside ? <div className="flex items-center gap-2 text-[11px] text-faint">{aside}</div> : null}
      </header>
      <div className={`relative min-h-0 flex-1 ${bodyClassName}`}>{children}</div>
    </section>
  );
}
