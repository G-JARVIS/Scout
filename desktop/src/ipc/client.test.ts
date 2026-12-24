// Tests for the shell's end of the handshake (T1.25).
//
// A fake socket rather than a real one: what is being tested is the order of
// the handshake and what happens when the core answers wrongly, and a real
// socket would only let the happy path be tested. The core's side has the
// matching tests against a real socket, in `tests/integration/test_ipc_server.py`.

import { describe, expect, it, vi } from "vitest";

import { connect, type SocketLike } from "./client";

class FakeSocket implements SocketLike {
  sent: string[] = [];
  closedWith: number[] = [];
  onopen: ((event: unknown) => void) | null = null;
  onmessage: ((event: { data: unknown }) => void) | null = null;
  onclose: ((event: { code: number }) => void) | null = null;
  onerror: ((event: unknown) => void) | null = null;

  send(data: string): void {
    this.sent.push(data);
  }

  close(code = 1000): void {
    this.closedWith.push(code);
  }

  open(): void {
    this.onopen?.(null);
  }

  deliver(frame: unknown): void {
    this.onmessage?.({ data: typeof frame === "string" ? frame : JSON.stringify(frame) });
  }

  closeFromCore(code: number): void {
    this.onclose?.({ code });
  }
}

const TOKEN = "a".repeat(64);

function helloOk(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    protocol: "1.0",
    id: crypto.randomUUID(),
    ts: new Date().toISOString(),
    type: "hello.ok",
    corr_id: null,
    payload: {
      core_version: "0.1.0",
      profile_name: "default",
      state: "idle",
      mode: null,
      offline: false,
      muted: false,
    },
    ...overrides,
  };
}

function attempt(socket: FakeSocket, onFrame = vi.fn()) {
  return {
    promise: connect({
      port: 51234,
      token: TOKEN,
      clientVersion: "0.1.0",
      onFrame,
      socket: () => socket,
      timeoutMs: 50,
    }),
    onFrame,
  };
}

describe("the handshake", () => {
  it("sends hello first and nothing else", async () => {
    const socket = new FakeSocket();
    const { promise } = attempt(socket);
    socket.open();

    expect(socket.sent).toHaveLength(1);
    const first = JSON.parse(socket.sent[0] ?? "") as Record<string, unknown>;
    expect(first["type"]).toBe("hello");

    socket.deliver(helloOk());
    await expect(promise).resolves.toMatchObject({ hello: { state: "idle" } });
  });

  it("connects to 127.0.0.1 rather than localhost", async () => {
    // localhost can resolve to ::1 first, and the core binds the address the
    // spec names.
    const socket = new FakeSocket();
    let url = "";
    const promise = connect({
      port: 7,
      token: TOKEN,
      clientVersion: "0.1.0",
      onFrame: vi.fn(),
      socket: (given) => {
        url = given;
        return socket;
      },
    });
    socket.open();
    socket.deliver(helloOk());
    await promise;

    expect(url).toBe("ws://127.0.0.1:7/ipc");
  });

  it("does not put the token in the URL", async () => {
    const socket = new FakeSocket();
    let url = "";
    const promise = connect({
      port: 7,
      token: TOKEN,
      clientVersion: "0.1.0",
      onFrame: vi.fn(),
      socket: (given) => {
        url = given;
        return socket;
      },
    });
    socket.open();
    socket.deliver(helloOk());
    await promise;

    expect(url).not.toContain(TOKEN);
  });

  it("refuses a frame that arrives before hello.ok", async () => {
    // Nothing else has proved the core is the core.
    const socket = new FakeSocket();
    const { promise } = attempt(socket);
    socket.open();
    socket.deliver({ ...helloOk(), type: "state.changed", payload: { state: "acting" } });

    await expect(promise).rejects.toThrow("before hello.ok");
    expect(socket.closedWith).not.toHaveLength(0);
  });

  it("refuses a core speaking a different protocol major", async () => {
    const socket = new FakeSocket();
    const { promise } = attempt(socket);
    socket.open();
    socket.deliver(helloOk({ protocol: "2.0" }));

    await expect(promise).rejects.toThrow("protocol 2.0");
  });

  it("accepts a core one minor version ahead", async () => {
    const socket = new FakeSocket();
    const { promise } = attempt(socket);
    socket.open();
    socket.deliver(helloOk({ protocol: "1.9" }));

    await expect(promise).resolves.toBeDefined();
  });

  it("gives up when the core says nothing", async () => {
    const socket = new FakeSocket();
    const { promise } = attempt(socket);
    socket.open();

    await expect(promise).rejects.toThrow("did not answer");
  });

  it("closes the socket when the handshake fails", async () => {
    // A failed handshake that leaves a socket open is a socket nobody owns.
    const socket = new FakeSocket();
    const { promise } = attempt(socket);
    socket.open();
    socket.deliver("not json at all");

    await expect(promise).rejects.toThrow();
    expect(socket.closedWith).not.toHaveLength(0);
  });

  it("reports the close code when the core rejects the token", async () => {
    const socket = new FakeSocket();
    const { promise } = attempt(socket);
    socket.open();
    socket.closeFromCore(4401);

    await expect(promise).rejects.toThrow("4401");
  });
});

describe("after the handshake", () => {
  async function connected() {
    const socket = new FakeSocket();
    const onFrame = vi.fn();
    const { promise } = attempt(socket, onFrame);
    socket.open();
    socket.deliver(helloOk());
    return { socket, onFrame, connection: await promise };
  }

  it("passes frames to the handler", async () => {
    const { socket, onFrame } = await connected();

    socket.deliver({ ...helloOk(), type: "pong" });

    expect(onFrame).toHaveBeenCalledTimes(1);
    expect(onFrame.mock.calls[0]?.[0]).toMatchObject({ type: "pong" });
  });

  it("ignores a frame it cannot read instead of passing it on", async () => {
    const { socket, onFrame } = await connected();

    socket.deliver("{broken");

    expect(onFrame).not.toHaveBeenCalled();
  });

  it("wraps what it sends in an envelope", async () => {
    const { socket, connection } = await connected();

    connection.send("ping", {});
    const sent = JSON.parse(socket.sent[1] ?? "") as Record<string, unknown>;

    expect(sent["type"]).toBe("ping");
    expect(sent["protocol"]).toBe("1.0");
    expect(typeof sent["id"]).toBe("string");
  });

  it("tells the supervisor whether a close was deliberate", async () => {
    // A core the user quit and a core that crashed look the same on the
    // socket, and only one of them should be restarted.
    const socket = new FakeSocket();
    const closes: { code: number; deliberate: boolean }[] = [];
    const promise = connect({
      port: 1,
      token: TOKEN,
      clientVersion: "0.1.0",
      onFrame: vi.fn(),
      onClose: (closed) => closes.push(closed),
      socket: () => socket,
    });
    socket.open();
    socket.deliver(helloOk());
    const connection = await promise;

    connection.close();
    socket.closeFromCore(1000);

    expect(closes).toEqual([{ code: 1000, deliberate: true }]);
  });

  it("reports a crash as not deliberate", async () => {
    const socket = new FakeSocket();
    const closes: { code: number; deliberate: boolean }[] = [];
    const promise = connect({
      port: 1,
      token: TOKEN,
      clientVersion: "0.1.0",
      onFrame: vi.fn(),
      onClose: (closed) => closes.push(closed),
      socket: () => socket,
    });
    socket.open();
    socket.deliver(helloOk());
    await promise;

    socket.closeFromCore(1006);

    expect(closes).toEqual([{ code: 1006, deliberate: false }]);
  });
});
