// Turning a path the core sent into something an <img> can load (T2.29).
//
// The core names a file in `%LOCALAPPDATA%\Scout\cache\`; a renderer cannot
// read a path, so Tauri's asset protocol serves it under a URL. Two things
// about this are deliberate:
//
// 1. **It can fail, and says so.** `convertFileSrc` reaches into the Tauri
//    internals, which are absent in a browser dev shell and in tests. A panel
//    that threw there would take the whole confirmation with it, so this
//    returns null and the panel shows what it knows in words instead.
// 2. **The scope is the cache folder, in `tauri.conf.json`.** This function
//    cannot widen it: a path outside that folder is refused by Tauri itself,
//    which is what keeps a `file://` in a frame from reading the disk.

import { convertFileSrc } from "@tauri-apps/api/core";

export function assetUrl(path: string): string | null {
  if (!path) {
    return null;
  }
  try {
    return convertFileSrc(path);
  } catch {
    return null;
  }
}
