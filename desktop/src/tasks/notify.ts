/**
 * Raising a Windows notification for a reminder (T2.16).
 *
 * `F14-tasks-and-reminders.md` §4.4. Here rather than in `App.tsx` for the
 * same reason the core link is: the component says *that* a reminder arrived,
 * and this file is the only thing that knows Tauri exists.
 *
 * Permission is asked for once and remembered by Windows. A refused
 * permission is not an error to report: the panel still opens with the
 * reminder in it, which is the part the user can act on.
 */
import {
  isPermissionGranted,
  requestPermission,
  sendNotification,
} from "@tauri-apps/plugin-notification";

export async function notifyReminder(title: string, body: string): Promise<void> {
  let allowed = await isPermissionGranted();
  if (!allowed) {
    allowed = (await requestPermission()) === "granted";
  }
  if (!allowed) return;
  // The title and nothing else (§6): a notification is visible to anyone
  // looking at the screen.
  sendNotification({ title, body });
}
