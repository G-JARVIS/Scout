// The shell's end of the IPC connection (T1.25).
//
// `05-ipc-protocol.md` §2, from the other side: connect, send `hello` first,
// and treat anything that arrives before `hello.ok` as a failure. The token
// comes from the caller and is used exactly once, in that first frame; it is
// never stored on the instance, never logged, and never put in the URL, which
// is why `connect` takes it as an argument rather than reading it from a field.
//
// Reconnection is deliberately not here. A disconnect means the core died, and
// a new core means a new token and a new port (§2), so reconnecting is the
// supervisor's job — this client connects once and reports when it is done.

import {
  envelope,
  isFrame,
  isProtocolCompatible,
  type ToCoreMessage,
  type ToShellMessage,
  type UnknownFrame,
} from "./index";

/** How long the core has to answer `hello`, in milliseconds. */
export const HELLO_TIMEOUT_MS = 5000;

/** What a closed connection tells the supervisor. */
export interface Closed {
  code: number;
  /** True when the shell closed it on purpose. */
  deliberate: boolean;
}

export type FrameHandler = (frame: UnknownFrame) => void;
export type CloseHandler = (closed: Closed) => void;

/** The subset of WebSocket this client uses, so a test can supply its own. */
export interface SocketLike {
  send(data: string): void;
  close(code?: number, reason?: string): void;
  onopen: ((event: unknown) => void) | null;
  onmessage: ((event: { data: unknown }) => void) | null;
  onclose: ((event: { code: number }) => void) | null;
  onerror: ((event: unknown) => void) | null;
}

export type SocketFactory = (url: string) => SocketLike;

export interface ConnectOptions {
  port: number;
  token: string;
  clientVersion: string;
  onFrame: FrameHandler;
  onClose?: CloseHandler;
  /** For tests; defaults to a real WebSocket. */
  socket?: SocketFactory;
  timeoutMs?: number;
}

/** A live connection to the core. */
export interface Connection {
  /** What the core reported about itself in `hello.ok`. */
  readonly hello: Extract<ToShellMessage, { type: "hello.ok" }>["payload"];
  /** Returns the frame's id, which an answer to it carries as `corr_id`. */
  send<T extends ToCoreMessage>(type: T["type"], payload: T["payload"]): string;
  close(): void;
}

class HandshakeError extends Error {}

/**
 * Connect to the core and complete the handshake.
 *
 * Resolves once `hello.ok` has arrived. Rejects when the core closes, answers
 * with anything else, or says nothing within the timeout — and in every one of
 * those cases the socket is closed before the rejection, so a failed handshake
 * never leaves a socket open.
 */
export async function connect(options: ConnectOptions): Promise<Connection> {
  const {
    port,
    token,
    clientVersion,
    onFrame,
    onClose,
    socket: factory = defaultFactory,
    timeoutMs = HELLO_TIMEOUT_MS,
  } = options;

  // 127.0.0.1, never "localhost": the name can resolve to ::1 first, and the
  // core binds the address the spec names.
  const socket = factory(`ws://127.0.0.1:${String(port)}/ipc`);

  return await new Promise<Connection>((resolve, reject) => {
    let settled = false;
    let deliberate = false;

    const timer = setTimeout(() => {
      fail(new HandshakeError("the core did not answer the handshake"));
    }, timeoutMs);

    function fail(error: Error): void {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      deliberate = true;
      socket.close();
      reject(error);
    }

    socket.onopen = () => {
      // The token's only appearance. It is not kept on this instance, so a
      // crash dump of the shell holds the handshake frame at most.
      socket.send(
        JSON.stringify(
          envelope<Extract<ToCoreMessage, { type: "hello" }>>("hello", {
            token,
            client: "desktop-shell",
            client_version: clientVersion,
          }),
        ),
      );
    };

    socket.onmessage = (event) => {
      const frame = parse(event.data);
      if (frame === null) {
        if (!settled) fail(new HandshakeError("the core sent a frame the shell cannot read"));
        return;
      }

      if (settled) {
        onFrame(frame);
        return;
      }

      if (frame.type !== "hello.ok") {
        // §2 step 5 in reverse: nothing else is accepted before `hello.ok`,
        // because nothing else has proved the core is the core.
        fail(new HandshakeError(`the core sent ${frame.type} before hello.ok`));
        return;
      }

      if (!isProtocolCompatible(frame.protocol)) {
        fail(new HandshakeError(`the core speaks protocol ${frame.protocol}`));
        return;
      }

      const hello = asHelloOk(frame.payload);
      if (hello === null) {
        fail(new HandshakeError("the core's hello.ok is missing fields the shell needs"));
        return;
      }

      settled = true;
      clearTimeout(timer);
      resolve({
        hello,
        send(type, payload) {
          const frame = envelope(type, payload);
          socket.send(JSON.stringify(frame));
          return frame.id;
        },
        close() {
          deliberate = true;
          socket.close(1000, "");
        },
      });
    };

    socket.onclose = (event) => {
      clearTimeout(timer);
      if (!settled) {
        settled = true;
        reject(new HandshakeError(`the core closed the connection (${String(event.code)})`));
        return;
      }
      onClose?.({ code: event.code, deliberate });
    };

    socket.onerror = () => {
      fail(new HandshakeError("the connection to the core failed"));
    };
  });
}

/**
 * Check a `hello.ok` payload before anything reads it.
 *
 * `05-ipc-protocol.md`: typed JSON validated on *both* sides. A cast here
 * would be the shell taking the core's word for it, which is the one thing the
 * protocol is written to avoid -- and the orb reads `state` on the first
 * frame, so a missing field would surface as a blank interface rather than as
 * a failed handshake.
 */
function asHelloOk(payload: Record<string, unknown>): Connection["hello"] | null {
  const required = ["core_version", "profile_name", "state", "offline", "muted"] as const;
  for (const field of required) {
    if (!(field in payload)) return null;
  }
  if (typeof payload["state"] !== "string") return null;
  return payload as unknown as Connection["hello"];
}

/** Parse one frame, or null when it is not one. */
function parse(data: unknown): UnknownFrame | null {
  if (typeof data !== "string") return null;
  let parsed: unknown;
  try {
    parsed = JSON.parse(data);
  } catch {
    return null;
  }
  return isFrame(parsed) ? parsed : null;
}

function defaultFactory(url: string): SocketLike {
  return new WebSocket(url) as unknown as SocketLike;
}
