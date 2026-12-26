// How old a memory is, in the words a person would use (F15 §7).
//
// The panel shows an age rather than a date because that is the question being
// asked of it: "how long has it known that?" A date is a lookup; "2 days ago"
// is an answer.

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

export function age(iso: string, now: number = Date.now()): string {
  const made = Date.parse(iso);
  if (Number.isNaN(made)) return "";
  const elapsed = Math.max(0, now - made);
  if (elapsed < MINUTE) return "just now";
  if (elapsed < HOUR) {
    const minutes = Math.floor(elapsed / MINUTE);
    return `${String(minutes)} min ago`;
  }
  if (elapsed < DAY) {
    const hours = Math.floor(elapsed / HOUR);
    return hours === 1 ? "an hour ago" : `${String(hours)} hours ago`;
  }
  const days = Math.floor(elapsed / DAY);
  return days === 1 ? "yesterday" : `${String(days)} days ago`;
}
