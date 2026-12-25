/**
 * A reminder's time, as a person reads it (T2.16).
 *
 * Its own file rather than the panel's: a component file that also exports a
 * function cannot be hot-reloaded, and the shell is developed with the panel
 * open.
 */

/** The clock time, with a weekday where the day is not today. */
export function said(remindAt: string | null): string {
  if (remindAt === null) return "";
  const when = new Date(remindAt);
  if (Number.isNaN(when.getTime())) return "";
  const today = new Date();
  const sameDay = when.toDateString() === today.toDateString();
  const clock = when.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
  return sameDay ? clock : `${when.toLocaleDateString(undefined, { weekday: "short" })} ${clock}`;
}
