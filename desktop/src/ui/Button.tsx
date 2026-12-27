import type { ButtonHTMLAttributes, JSX } from "react";

export interface ButtonProps extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, "className"> {
  /**
   * `primary` is the one thing a view is for, and wears the accent. `plain` is
   * everything else. `quiet` has no border, for a row that repeats.
   */
  kind?: "primary" | "plain" | "quiet";
}

const KINDS = {
  primary: "accent border-transparent font-semibold hover:brightness-110",
  plain: "border-edge bg-raised font-semibold text-ink hover:border-ink",
  quiet: "border-transparent text-quiet hover:text-ink",
} as const;

export function Button({
  kind = "plain",
  type = "button",
  ...rest
}: ButtonProps): JSX.Element {
  return (
    <button
      type={type}
      className={`quick min-h-8 rounded-card border px-4 py-1 text-body disabled:opacity-50 ${KINDS[kind]}`}
      {...rest}
    />
  );
}
