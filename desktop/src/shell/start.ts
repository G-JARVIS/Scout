// Starting the shell (T1.26, T1.27, T1.28).
//
// This is the only file that knows about Tauri. Everything else takes a
// `CoreLink`, a `Host` or a frame, which is why the rest of the shell can be
// tested without a Tauri build -- and why this file holds no logic worth
// testing: it wires, and nothing else.

import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";

import { connect } from "../ipc/client";
import { Supervisor, randomToken, type Endpoint, type Host } from "../core/supervisor";
import { installUpdate, readStatus, type Updates } from "../updates/updates";
import { Hotkey } from "./hotkey";
import { SupervisorLink } from "./link";
import { OrbFollower } from "./orb";
import { TrayFollower } from "./tray";

/** The shell's own version, reported in the handshake. */
const CLIENT_VERSION = "0.1.0";

/**
 * Subscribe to the Ctrl+Space event (T1.9).
 *
 * Exported separately from `startShell` because the command box is not part of
 * the connection: the key works whether or not the core is up, and the box
 * itself refuses to submit when it is down.
 */
export function onCommandBox(open: () => void): () => void {
  const pending = listen("scout://command-box", () => {
    open();
  });
  return () => {
    void pending.then((unlisten) => {
      unlisten();
    });
  };
}

/** Subscribe to "Settings" in the tray, which has already opened the window. */
export function onSettings(open: () => void): () => void {
  const pending = listen("scout://settings", () => {
    open();
  });
  return () => {
    void pending.then((unlisten) => {
      unlisten();
    });
  };
}

/**
 * Store a provider key, for the fourth step of setup (T2.41).
 *
 * The only secret the shell ever handles, and it does not handle it for long:
 * the Rust side runs `scout keys set <provider> --stdin` and writes the key to
 * the core's standard input. Not a frame, because `05-ipc-protocol.md` §8 says
 * a secret is never sent over IPC, and not an argument, because another
 * process can read this one's command line.
 */
export async function storeProviderKey(provider: string, key: string): Promise<void> {
  await invoke("store_provider_key", { provider, key });
}

/** Remove a provider key. The core looks again when it is sent `setup.refresh`. */
export async function removeProviderKey(provider: string): Promise<void> {
  await invoke("remove_provider_key", { provider });
}

/** Scout's own window (`src-tauri/src/window.rs`). */
export const scoutWindow = {
  /** Where it can be seen, without the focus. `asking` holds it in front. */
  raise: (asking: boolean): void => {
    void invoke("raise_scout", { asking });
  },
  /** A question is over: as it was before. */
  settle: (done: boolean): void => {
    void invoke("settle_scout", { done });
  },
  hide: (): void => {
    void invoke("hide_scout");
  },
  open: (): void => {
    void invoke("open_scout");
  },
};

/** Start the core, connect to it, and return the link the interface uses. */
export function startShell(): {
  link: SupervisorLink;
  supervisor: Supervisor;
  updates: Updates;
  hotkey: Hotkey;
} {
  const link = new SupervisorLink();

  const host: Host = {
    startCore: (token) => invoke<Endpoint>("start_core", { token }),
    stopCore: async () => {
      await invoke("stop_core");
    },
    onCoreExit: (handler) => {
      const pending = listen("core://exited", () => {
        handler();
      });
      return () => {
        void pending.then((unlisten) => {
          unlisten();
        });
      };
    },
    connect,
    randomToken,
    wait: (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
    now: () => performance.now(),
  };

  const passOn = (config: unknown): void => {
    if (typeof config === "string") supervisor.send("remote.config", { config });
  };

  const supervisor = new Supervisor({
    host,
    clientVersion: CLIENT_VERSION,
    onFrame: (frame) => {
      link.deliver(frame);
      hotkey.onFrame(frame);
      orb.onFrame(frame);
      tray.onFrame(frame);
    },
    onStatus: (status) => {
      link.report(status);
      orb.onConnection(status.state === "running");
      // What the core was started with may be older than this by now (T3.19).
      if (status.state === "running") {
        void invoke("remote_config").then(passOn);
      }
    },
  });
  link.attach(supervisor);
  const orb = new OrbFollower({
    show: (view, level) => {
      void invoke("show_orb", { view, level });
    },
    place: (at) => {
      void invoke("place_orb", { at });
    },
  });
  const tray = new TrayFollower((muted, wakeWord) => {
    void invoke("tell_tray", { muted, wakeWord });
  });
  const hotkey = new Hotkey((combination) => invoke("set_hotkey", { combination }));

  // The tray does nothing itself; each entry asks the core through the same
  // link the interface uses (F9 §5).
  void listen<boolean>("scout://set-mute", (event) => {
    supervisor.send("mic.mute", { muted: event.payload });
  });
  void listen<boolean>("scout://set-wake-word", (event) => {
    supervisor.send("settings.set", { key: "wake_word", value: event.payload ? "bundled" : "off" });
  });
  void listen("scout://quit", () => {
    // There is no shell-to-core "please shut down": `shutdown` travels the
    // other way, and the core is this process's child. So quitting is stopping
    // the child and then exiting, in that order, which is also what F9 AC9
    // asks for -- both processes gone.
    void supervisor.stop().then(() => invoke("quit_shell"));
  });

  void listen<[number, number]>("scout://orb-moved", (event) => {
    supervisor.send("settings.set", { key: "orb_position", value: event.payload });
  });

  // Push-to-talk (T1.1) reaches the core the same way.
  void listen("scout://capture-start", () => {
    supervisor.send("capture.start", { trigger: "hotkey", dictation: false });
  });
  void listen("scout://capture-stop", () => {
    supervisor.send("capture.stop", { reason: "hotkey_released" });
  });

  void listen("scout://remote-config", (event) => {
    passOn(event.payload);
  });

  const updates: Updates = {
    status: async () => readStatus(await invoke("update_status")),
    onChange: (listener) => {
      const pending = listen("scout://update", () => {
        listener();
      });
      return () => {
        void pending.then((unlisten) => {
          unlisten();
        });
      };
    },
    install: (version) =>
      installUpdate(
        version,
        {
          download: () => invoke("download_update", { version }),
          install: () => invoke("install_update"),
        },
        supervisor,
      ),
  };

  void supervisor.start();
  return { link, supervisor, updates, hotkey };
}
