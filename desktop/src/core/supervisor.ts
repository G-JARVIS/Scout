// Starting the core and keeping it started (T1.28).
//
// `02-architecture.md` §3: the shell owns the core's lifetime. The mechanism
// -- spawn, read the port, notice an exit -- is in `src-tauri/src/sidecar.rs`;
// the policy is here, because policy is what needs testing and this is the
// side that can be tested without building a Tauri app.
//
// The token is generated here, per `05-ipc-protocol.md` §2 step 1: 32 random
// bytes, hex-encoded, from the platform CSPRNG. A fresh one for every start,
// since "Restarting the core -- including the shell's crash-restart -- means a
// new token and a new port".

import type { connect, Connection } from "../ipc/client";

/** How many times a crashing core is restarted before the shell gives up. */
export const MAX_RESTARTS = 5;

/** The first wait between restarts, in milliseconds; it doubles each time. */
export const FIRST_BACKOFF_MS = 1000;

/**
 * How long the core must stay up for the restart count to reset.
 *
 * Without this, a core that crashes once a day eventually exhausts the budget
 * and stops being restarted at all, which is the opposite of what a crash
 * budget is for.
 */
export const HEALTHY_MS = 60_000;

export interface Endpoint {
  port: number;
}

/** What the supervisor needs from the shell around it, so tests can supply it. */
export interface Host {
  startCore(token: string): Promise<Endpoint>;
  stopCore(): Promise<void>;
  onCoreExit(handler: () => void): () => void;
  connect: typeof connect;
  randomToken(): string;
  wait(ms: number): Promise<void>;
  now(): number;
}

export type Status =
  | { state: "starting" }
  | { state: "running"; port: number }
  | { state: "restarting"; attempt: number }
  | { state: "failed"; reason: string };

export interface SupervisorOptions {
  host: Host;
  clientVersion: string;
  onFrame: (frame: Parameters<Parameters<typeof connect>[0]["onFrame"]>[0]) => void;
  onStatus?: (status: Status) => void;
}

/**
 * Keeps one core running and one connection to it.
 *
 * A crash is not an error state the user has to act on: the core is restarted
 * behind the orb, and only a core that will not stay up is reported.
 */
export class Supervisor {
  private connection: Connection | null = null;
  private restarts = 0;
  private startedAt = 0;
  private stopped = false;
  private unlisten: (() => void) | null = null;

  constructor(private readonly options: SupervisorOptions) {}

  get port(): number | null {
    return this.connection === null ? null : this.currentPort;
  }

  private currentPort = 0;

  /** Start the core and connect to it. */
  async start(): Promise<void> {
    this.stopped = false;
    this.report({ state: "starting" });
    this.unlisten ??= this.options.host.onCoreExit(() => {
      void this.handleExit();
    });
    try {
      await this.launch();
    } catch {
      // The first start can fail as a restart can: a port, a slow disk. It gets the
      // same chances, and then it is said.
      await this.startAgain();
    }
  }

  /** Send a message to the core, if there is one to send it to. */
  send<T extends { type: string; payload: unknown }>(
    type: T["type"],
    payload: T["payload"],
  ): string | undefined {
    // Dropped rather than queued while the core is restarting: a confirmation
    // answered during a restart is an answer to a question nothing is asking
    // any more.
    return this.connection?.send(type as never, payload as never);
  }

  /** Stop the core and stay stopped. */
  async stop(): Promise<void> {
    this.stopped = true;
    this.unlisten?.();
    this.unlisten = null;
    this.connection?.close();
    this.connection = null;
    await this.options.host.stopCore();
  }

  private async launch(): Promise<void> {
    const { host, clientVersion, onFrame } = this.options;
    // A new token for every start, used once, in the handshake frame.
    const token = host.randomToken();
    const endpoint = await host.startCore(token);
    this.connection = await host.connect({
      port: endpoint.port,
      token,
      clientVersion,
      onFrame,
      onClose: () => {
        void this.handleExit();
      },
    });
    this.currentPort = endpoint.port;
    this.startedAt = host.now();
    this.report({ state: "running", port: endpoint.port });
  }

  private async handleExit(): Promise<void> {
    if (this.stopped || this.connection === null) return;
    this.connection = null;

    // A core that ran for a while and then died is a different thing from one
    // that cannot start: the first gets a fresh budget.
    if (this.options.host.now() - this.startedAt >= HEALTHY_MS) {
      this.restarts = 0;
    }
    await this.startAgain();
  }

  private async startAgain(): Promise<void> {
    while (this.restarts < MAX_RESTARTS) {
      this.restarts += 1;
      this.report({ state: "restarting", attempt: this.restarts });
      await this.options.host.wait(FIRST_BACKOFF_MS * 2 ** (this.restarts - 1));
      // Through a method, not the field: `stop` can be called during that
      // wait, and a field the compiler watched being checked above is a field
      // it believes it already knows the value of.
      if (this.isStopped()) return;
      try {
        await this.launch();
        return;
      } catch {
        // Why it failed is in the core's log; what matters here is whether
        // there is any budget left to try again.
        continue;
      }
    }

    this.report({
      state: "failed",
      reason: `the core stopped ${String(MAX_RESTARTS)} times; see the core log`,
    });
  }

  private isStopped(): boolean {
    return this.stopped;
  }

  private report(status: Status): void {
    this.options.onStatus?.(status);
  }
}

/** 32 random bytes, hex-encoded (`05-ipc-protocol.md` §2 step 1). */
export function randomToken(): string {
  const bytes = new Uint8Array(32);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
}
