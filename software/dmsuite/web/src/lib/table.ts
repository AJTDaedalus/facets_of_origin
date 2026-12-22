// The table socket: hello with the last sequence number seen, then live events. On a dropped connection
// it reconnects with backoff and asks only for what it missed (DESIGN D-S3).
export interface TableEvent {
  seq: number;
  ts: string;
  actor: number | null;
  type: string;
  audience: string;
  payload: Record<string, any>;
}

/** `live` is false for history replayed on connect, true for events as they happen. */
type Listener = (e: TableEvent, live: boolean) => void;
type StatusListener = (s: "connecting" | "open" | "closed", detail?: string) => void;

export class Table {
  private ws: WebSocket | null = null;
  private lastSeq = 0;
  private seen = new Set<number>();
  private stopped = false;
  private retry = 500;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private pending = new Map<string, { ok: () => void; fail: (m: string) => void }>();
  private counter = 0;
  role = "";
  userId = 0;
  /** Messages that aren't stored events: map pings, new members for the GMs, and who's here. */
  onTransient: ((msg: any) => void) | null = null;

  constructor(private campaign: number, private token: string, private onEvent: Listener,
              private onStatus: StatusListener) {}

  start(): void {
    this.stopped = false;
    this.open();
  }

  stop(): void {
    this.stopped = true;
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    this.ws?.close();
  }

  private open(): void {
    if (this.stopped) return;
    this.onStatus("connecting");
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws`);
    this.ws = ws;
    ws.onopen = () => ws.send(JSON.stringify({ type: "hello", token: this.token, campaign: this.campaign,
                                                since: this.lastSeq, presence: true }));
    ws.onmessage = (m) => this.handle(JSON.parse(m.data));
    ws.onclose = () => {
      this.onStatus("closed");
      for (const p of this.pending.values()) p.fail("connection lost");
      this.pending.clear();
      if (!this.stopped) {
        this.timer = setTimeout(() => this.open(), this.retry);
        this.retry = Math.min(this.retry * 2, 8000);
      }
    };
  }

  private handle(msg: any): void {
    if (msg.type === "welcome") {
      this.retry = 500;
      this.role = msg.role;
      this.userId = msg.user_id;
      this.onStatus("open", msg.role);
      for (const e of msg.events as TableEvent[]) this.accept(e);
    } else if (msg.type === "backlog") {
      for (const e of msg.events as TableEvent[]) this.accept(e);
    } else if (msg.type === "event") {
      this.accept(msg.event, true);
    } else if (msg.type === "point" || msg.type === "member" || msg.type === "member.gone" || msg.type === "presence") {
      this.onTransient?.(msg);
    } else if (msg.type === "closed") {
      this.stopped = true;                        // removed, logged out or expired: don't reconnect
      this.onStatus("closed", msg.reason);
    } else if (msg.type === "ack" || msg.type === "error") {
      const p = msg.cid ? this.pending.get(msg.cid) : undefined;
      if (p) {
        this.pending.delete(msg.cid);
        msg.type === "ack" ? p.ok() : p.fail(msg.message);
      } else if (msg.type === "error" && !msg.cid) {
        this.stopped = true;                      // refused at hello: don't keep retrying
        this.onStatus("closed");
      }
    }
  }

  // Two requests can finish in either order, so a live event may arrive after a later one. Each is taken
  // once, by its sequence number (review K8); a resync overlapping live pushes is dropped the same way.
  private accept(e: TableEvent, live = false): void {
    if (this.seen.has(e.seq) || (e.seq <= this.lastSeq - 1000)) return;
    this.seen.add(e.seq);
    if (this.seen.size > 2000) for (const s of [...this.seen].slice(0, 1000)) this.seen.delete(s);
    this.lastSeq = Math.max(this.lastSeq, e.seq);
    this.onEvent(e, live);
  }

  send(msg: Record<string, unknown>): Promise<void> {
    return new Promise((ok, fail) => {
      if (!this.ws || this.ws.readyState !== WebSocket.OPEN) return fail("not connected");
      const cid = `c${++this.counter}`;
      this.pending.set(cid, { ok, fail });
      this.ws.send(JSON.stringify({ ...msg, cid }));
    });
  }
}
