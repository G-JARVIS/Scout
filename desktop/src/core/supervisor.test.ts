// Tests for the restart policy (T1.28).
//
// The policy is the part worth testing, and it is here rather than in Rust for
// exactly that reason: these run in a second, with no Tauri build.

import { describe, expect, it, vi } from "vitest";

import {
  FIRST_BACKOFF_MS,
  HEALTHY_MS,
  MAX_RESTARTS,
  Supervisor,
  randomToken,
  type Host,
  type Status,
} from "./supervisor";

interface Harness {
  host: Host;
  tokens: string[];
  starts: number;
  statuses: Status[];
  waits: number[];
  crash: () => void;
  failNextStarts: (count: number) => void;
  advance: (ms: number) => void;
}

function harness(): Harness {
  let exitHandler: (() => void) | null = null;
  let clock = 0;
  let failures = 0;
  const state = {
    tokens: [] as string[],
    starts: 0,
    statuses: [] as Status[],
    waits: [] as number[],
  };

  const host: Host = {
    startCore: (token) => {
      state.tokens.push(token);
      state.starts += 1;
      if (failures > 0) {
        failures -= 1;
        return Promise.reject(new Error("the core would not start"));
      }
      return Promise.resolve({ port: 50000 + state.starts });
    },
    stopCore: () => Promise.resolve(),
    onCoreExit: (handler) => {
      exitHandler = handler;
      return () => {
        exitHandler = null;
      };
    },
    connect: (options) =>
      Promise.resolve({
        hello: {
          core_version: "0.1.0",
          profile_name: "default",
          state: "idle",
          mode: null,
          offline: false,
          muted: false,
        } as never,
        send: vi.fn(),
        close: vi.fn(),
        port: options.port,
      } as never),
    randomToken: () => `token-${String(state.starts)}`.padEnd(64, "0"),
    wait: (ms) => {
      state.waits.push(ms);
      clock += ms;
      return Promise.resolve();
    },
    now: () => clock,
  };

  return {
    host,
    get tokens() {
      return state.tokens;
    },
    get starts() {
      return state.starts;
    },
    get statuses() {
      return state.statuses;
    },
    get waits() {
      return state.waits;
    },
    crash: () => exitHandler?.(),
    failNextStarts: (count) => {
      failures = count;
    },
    advance: (ms) => {
      clock += ms;
    },
  };
}

function supervisor(h: Harness): Supervisor {
  return new Supervisor({
    host: h.host,
    clientVersion: "0.1.0",
    onFrame: vi.fn(),
    onStatus: (status) => h.statuses.push(status),
  });
}

describe("starting the core", () => {
  it("starts it and reports the port", async () => {
    const h = harness();
    await supervisor(h).start();

    expect(h.starts).toBe(1);
    expect(h.statuses.at(-1)).toEqual({ state: "running", port: 50001 });
  });

  it("uses a fresh token for every start", async () => {
    // `05-ipc-protocol.md` §2: a token is valid for one launch of the core.
    const h = harness();
    const scout = supervisor(h);
    await scout.start();
    h.crash();
    await Promise.resolve();
    await new Promise((resolve) => setTimeout(resolve, 0));

    expect(new Set(h.tokens).size).toBe(h.tokens.length);
  });
});

describe("a core that crashes", () => {
  it("is restarted", async () => {
    const h = harness();
    const scout = supervisor(h);
    await scout.start();

    h.crash();
    await new Promise((resolve) => setTimeout(resolve, 0));

    expect(h.starts).toBe(2);
    expect(h.statuses.some((status) => status.state === "restarting")).toBe(true);
  });

  it("is waited for a little longer each time", async () => {
    // A core that cannot start should not be hammered; the user is waiting,
    // so the first wait is a second rather than a minute.
    const h = harness();
    const scout = supervisor(h);
    await scout.start();
    h.failNextStarts(3);

    h.crash();
    await new Promise((resolve) => setTimeout(resolve, 0));

    expect(h.waits.slice(0, 3)).toEqual([
      FIRST_BACKOFF_MS,
      FIRST_BACKOFF_MS * 2,
      FIRST_BACKOFF_MS * 4,
    ]);
  });

  it("has the same chances when the first start fails", async () => {
    const h = harness();
    h.failNextStarts(1);
    await supervisor(h).start();
    expect(h.statuses.at(-1)?.state).toBe("running");

    const never = harness();
    never.failNextStarts(MAX_RESTARTS + 1);
    await supervisor(never).start();
    expect(never.statuses.at(-1)?.state).toBe("failed");
  });

  it("is given up on after the budget runs out", async () => {
    const h = harness();
    const scout = supervisor(h);
    await scout.start();
    h.failNextStarts(MAX_RESTARTS);

    h.crash();
    await new Promise((resolve) => setTimeout(resolve, 0));

    const last = h.statuses.at(-1);
    expect(last?.state).toBe("failed");
    expect(last?.state === "failed" ? last.reason : "").toContain("see the core log");
  });

  it("gets a fresh budget once it has stayed up a while", async () => {
    // Without this, a core that crashes once a day eventually stops being
    // restarted at all, which is the opposite of what a budget is for. The
    // retries themselves only add up to 31 s, so the clock is moved on here
    // rather than waited out.
    const h = harness();
    const scout = supervisor(h);
    await scout.start();
    h.failNextStarts(MAX_RESTARTS - 1);
    h.crash();
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(h.statuses.at(-1)?.state).toBe("running");

    h.advance(HEALTHY_MS);
    h.crash();
    await new Promise((resolve) => setTimeout(resolve, 0));

    expect(h.statuses.at(-1)?.state).toBe("running");
  });

  it("keeps the budget when it crashes again straight away", async () => {
    // The other half of the same rule: a core that dies immediately after a
    // restart has not proved anything, so its attempts still count.
    const h = harness();
    const scout = supervisor(h);
    await scout.start();
    h.failNextStarts(MAX_RESTARTS - 1);
    h.crash();
    await new Promise((resolve) => setTimeout(resolve, 0));

    h.failNextStarts(MAX_RESTARTS);
    h.crash();
    await new Promise((resolve) => setTimeout(resolve, 0));

    expect(h.statuses.at(-1)?.state).toBe("failed");
  });
});

describe("a core the user stopped", () => {
  it("is not restarted", async () => {
    const h = harness();
    const scout = supervisor(h);
    await scout.start();

    await scout.stop();
    h.crash();
    await new Promise((resolve) => setTimeout(resolve, 0));

    expect(h.starts).toBe(1);
  });
});

describe("the token", () => {
  it("is 32 bytes, hex-encoded", () => {
    // §2 step 1, exactly.
    const token = randomToken();

    expect(token).toMatch(/^[0-9a-f]{64}$/);
  });

  it("is different every time", () => {
    expect(randomToken()).not.toBe(randomToken());
  });
});
