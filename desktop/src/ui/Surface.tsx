import { useId, type JSX, type ReactNode } from "react";

export interface PanelProps {
  title: string;
  /** Beside the title: a close button, usually. */
  aside?: ReactNode;
  children: ReactNode;
}

/** Glass over whatever is behind it, named by its title. */
export function Panel({ title, aside, children }: PanelProps): JSX.Element {
  const id = useId();
  return (
    <section
      aria-labelledby={id}
      className="glass arrive rounded-panel border border-hairline p-6 shadow-panel"
    >
      <header className="mb-4 flex items-center justify-between gap-4">
        <h2 id={id} className="text-title font-semibold">
          {title}
        </h2>
        {aside}
      </header>
      {children}
    </section>
  );
}

export interface CardProps {
  /** What a screen reader calls it. A card with no name is not a landmark. */
  label?: string;
  children: ReactNode;
}

export function Card({ label, children }: CardProps): JSX.Element {
  const look = "rounded-card border border-hairline bg-raised p-4";
  return label === undefined ? (
    <div className={look}>{children}</div>
  ) : (
    <section aria-label={label} className={look}>
      {children}
    </section>
  );
}
