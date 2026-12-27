import type { JSX, ReactNode } from "react";

export interface NoticeProps {
  /** `problem` is announced at once. There is no red: words and an icon say it. */
  kind?: "problem" | "note";
  children: ReactNode;
}

export function Notice({ kind = "note", children }: NoticeProps): JSX.Element {
  return (
    <p role={kind === "problem" ? "alert" : "note"} className="flex gap-2 text-label text-ink">
      <svg
        aria-hidden="true"
        viewBox="0 0 20 20"
        className="size-5 shrink-0 fill-none stroke-current"
        strokeWidth="1.5"
        strokeLinecap="round"
      >
        {kind === "problem" ? (
          <path d="M10 3 18 17H2L10 3Zm0 5v4m0 2.5v.01" strokeLinejoin="round" />
        ) : (
          <path d="M10 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm0 7v5m0-8v.01" />
        )}
      </svg>
      <span>{children}</span>
    </p>
  );
}
