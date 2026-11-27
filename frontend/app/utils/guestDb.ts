/**
 * A tiny, sessionStorage-backed stand-in for the parts of the Supabase client
 * the app uses (`from(...)` query builder and `channel(...)` realtime), so
 * pages can run unchanged for guests. Supports: select (incl. count/head),
 * insert, update, upsert, delete, eq, neq, in, is, match, order, limit,
 * single, maybeSingle; realtime postgres_changes with `col=eq.x` /
 * `col=in.(a,b)` filters.
 *
 * Column lists in select() are ignored (whole rows are returned); callers only
 * read the fields they asked for.
 */

import { GUEST_PREFIX, getGuestId, notifyGuestChange } from "./guest";

type Row = Record<string, any>;

export interface GuestResult<T = any> {
  data: T;
  error: { message: string; code?: string; details?: string } | null;
  count: number | null;
  status: number;
  statusText: string;
}

/** Tables whose `id` column is a database serial (number) rather than a uuid. */
const NUMERIC_ID_TABLES = new Set(["experiments"]);

const tableKey = (table: string) => `${GUEST_PREFIX}table:${table}`;
const seqKey = (table: string) => `${GUEST_PREFIX}seq:${table}`;

function storage(): Storage {
  return window.sessionStorage;
}

export function readTable(table: string): Row[] {
  try {
    const raw = storage().getItem(tableKey(table));
    const rows = raw ? JSON.parse(raw) : [];
    return Array.isArray(rows) ? rows : [];
  } catch {
    return [];
  }
}

function writeTable(table: string, rows: Row[]) {
  storage().setItem(tableKey(table), JSON.stringify(rows));
}

function nextNumericId(table: string): number {
  const current = Number(storage().getItem(seqKey(table)) || "0");
  const next = current + 1;
  storage().setItem(seqKey(table), String(next));
  return next;
}

const clone = <T,>(v: T): T => (v === undefined ? v : JSON.parse(JSON.stringify(v)));

function seededRows(table: string): Row[] | null {
  // Pages look up the current user's profile row; give guests a stand-in.
  if (table === "user_emails") {
    const guestId = getGuestId();
    if (!guestId) return [];
    return [
      {
        uuid: guestId,
        user_id: guestId,
        user_email: "Guest",
        pic_url: null,
        credits: 0,
        free_credits: 0,
      },
    ];
  }
  // Billing/usage rows are never created for guests.
  if (table === "tokens" || table === "dashboard") return [];
  return null;
}

// ---------------------------------------------------------------------------
// Realtime emulation

type ChangeEvent = "INSERT" | "UPDATE" | "DELETE";
interface Listener {
  event: ChangeEvent | "*";
  table: string;
  filter?: string;
  callback: (payload: { eventType: ChangeEvent; new: Row; old: Row; table: string; schema: string }) => void;
}

const channels = new Set<GuestChannel>();

function matchesRealtimeFilter(filter: string | undefined, row: Row): boolean {
  if (!filter) return true;
  const m = filter.match(/^([^=]+)=(eq|in)\.(.*)$/);
  if (!m) return true;
  const [, col, op, raw] = m;
  const value = row[col];
  if (op === "eq") return String(value) === raw;
  const list = raw.replace(/^\(/, "").replace(/\)$/, "").split(",");
  return list.includes(String(value));
}

function broadcast(table: string, eventType: ChangeEvent, newRow: Row, oldRow: Row) {
  const target = eventType === "DELETE" ? oldRow : newRow;
  channels.forEach((ch) => ch._dispatch(table, eventType, clone(newRow), clone(oldRow), target));
}

export class GuestChannel {
  private listeners: Listener[] = [];
  private subscribed = false;
  constructor(public readonly topic: string) {}

  on(_type: string, opts: { event?: string; table?: string; filter?: string }, callback: Listener["callback"]) {
    this.listeners.push({
      event: (opts.event as Listener["event"]) || "*",
      table: opts.table || "",
      filter: opts.filter,
      callback,
    });
    return this;
  }

  subscribe(cb?: (status: string) => void) {
    this.subscribed = true;
    channels.add(this);
    cb?.("SUBSCRIBED");
    return this;
  }

  unsubscribe() {
    this.subscribed = false;
    channels.delete(this);
    return Promise.resolve("ok");
  }

  _dispatch(table: string, eventType: ChangeEvent, newRow: Row, oldRow: Row, target: Row) {
    if (!this.subscribed) return;
    for (const l of this.listeners) {
      if (l.table !== table) continue;
      if (l.event !== "*" && l.event !== eventType) continue;
      if (!matchesRealtimeFilter(l.filter, target)) continue;
      // Deliver async like the real socket would.
      setTimeout(() => l.callback({ eventType, new: newRow, old: oldRow, table, schema: "public" }), 0);
    }
  }
}

// ---------------------------------------------------------------------------
// Query builder

type Filter = (row: Row) => boolean;
type Op = "select" | "insert" | "update" | "upsert" | "delete";

const loose = (a: any, b: any) => a === b || (a != null && b != null && String(a) === String(b));

function compare(a: any, b: any): number {
  if (a == null && b == null) return 0;
  if (a == null) return 1;
  if (b == null) return -1;
  if (typeof a === "number" && typeof b === "number") return a - b;
  return String(a) < String(b) ? -1 : String(a) > String(b) ? 1 : 0;
}

class GuestQuery implements PromiseLike<GuestResult> {
  private op: Op = "select";
  private payload: Row[] = [];
  private patch: Row = {};
  private onConflict: string | null = null;
  private filters: Filter[] = [];
  private orders: { col: string; ascending: boolean }[] = [];
  private limitN: number | null = null;
  private returning = false;
  private countMode = false;
  private head = false;
  private singleMode: "single" | "maybe" | null = null;

  constructor(private readonly table: string) {}

  select(_columns?: string, opts?: { count?: string; head?: boolean }) {
    if (this.op === "select") {
      this.countMode = opts?.count === "exact";
      this.head = !!opts?.head;
    } else {
      this.returning = true;
    }
    return this;
  }
  insert(rows: Row | Row[]) {
    this.op = "insert";
    this.payload = clone(Array.isArray(rows) ? rows : [rows]);
    return this;
  }
  upsert(rows: Row | Row[], opts?: { onConflict?: string }) {
    this.op = "upsert";
    this.payload = clone(Array.isArray(rows) ? rows : [rows]);
    this.onConflict = opts?.onConflict || null;
    return this;
  }
  update(patch: Row) {
    this.op = "update";
    this.patch = clone(patch);
    return this;
  }
  delete() {
    this.op = "delete";
    return this;
  }
  eq(col: string, value: any) {
    this.filters.push((r) => loose(r[col], value));
    return this;
  }
  neq(col: string, value: any) {
    this.filters.push((r) => !loose(r[col], value));
    return this;
  }
  in(col: string, values: any[]) {
    this.filters.push((r) => values.some((v) => loose(r[col], v)));
    return this;
  }
  is(col: string, value: any) {
    this.filters.push((r) => (value === null ? r[col] == null : r[col] === value));
    return this;
  }
  match(obj: Row) {
    Object.entries(obj).forEach(([k, v]) => this.eq(k, v));
    return this;
  }
  order(col: string, opts?: { ascending?: boolean }) {
    this.orders.push({ col, ascending: opts?.ascending !== false });
    return this;
  }
  limit(n: number) {
    this.limitN = n;
    return this;
  }
  single() {
    this.singleMode = "single";
    return this;
  }
  maybeSingle() {
    this.singleMode = "maybe";
    return this;
  }

  then<R1 = GuestResult, R2 = never>(
    onfulfilled?: ((value: GuestResult) => R1 | PromiseLike<R1>) | null,
    onrejected?: ((reason: any) => R2 | PromiseLike<R2>) | null
  ): PromiseLike<R1 | R2> {
    return Promise.resolve()
      .then(() => this.execute())
      .then(onfulfilled, onrejected);
  }

  private matches(row: Row) {
    return this.filters.every((f) => f(row));
  }

  private ok(data: any, count: number | null = null, status = 200): GuestResult {
    return { data, error: null, count, status, statusText: "OK" };
  }

  private fail(message: string, code?: string, status = 400): GuestResult {
    return { data: null, error: { message, code }, count: null, status, statusText: "Error" };
  }

  private shape(rows: Row[]): GuestResult {
    if (this.singleMode) {
      if (rows.length === 1) return this.ok(clone(rows[0]));
      if (rows.length === 0 && this.singleMode === "maybe") return this.ok(null);
      return this.fail(
        "JSON object requested, multiple (or no) rows returned",
        "PGRST116",
        406
      );
    }
    return this.ok(clone(rows));
  }

  private withDefaults(row: Row): Row {
    const out = { ...row };
    if (out.id == null) {
      out.id = NUMERIC_ID_TABLES.has(this.table) ? nextNumericId(this.table) : crypto.randomUUID();
    }
    if (out.created_at == null) out.created_at = new Date().toISOString();
    return out;
  }

  private execute(): GuestResult {
    if (typeof window === "undefined") return this.fail("Guest storage is not available");
    const seeded = seededRows(this.table);
    try {
      if (seeded) {
        // Read-only stand-in tables: reads see the seed, writes are no-ops.
        if (this.op !== "select") return this.ok(this.returning ? [] : null, null, 201);
        let rows = seeded.filter((r) => this.matches(r));
        if (this.countMode && this.head) return this.ok(null, rows.length);
        return this.shape(rows);
      }

      const rows = readTable(this.table);

      if (this.op === "select") {
        let result = rows.filter((r) => this.matches(r));
        const total = result.length;
        for (const o of [...this.orders].reverse()) {
          result = [...result].sort((a, b) => (o.ascending ? 1 : -1) * compare(a[o.col], b[o.col]));
        }
        if (this.limitN != null) result = result.slice(0, this.limitN);
        if (this.head) return this.ok(null, this.countMode ? total : null);
        const res = this.shape(result);
        if (this.countMode) res.count = total;
        return res;
      }

      if (this.op === "insert" || this.op === "upsert") {
        const conflictCols = (this.onConflict || "id").split(",").map((c) => c.trim());
        const written: Row[] = [];
        const events: [ChangeEvent, Row, Row][] = [];
        for (const raw of this.payload) {
          const idx =
            this.op === "upsert"
              ? rows.findIndex((r) => conflictCols.every((c) => raw[c] != null && loose(r[c], raw[c])))
              : -1;
          if (idx >= 0) {
            const old = rows[idx];
            rows[idx] = { ...old, ...raw };
            written.push(rows[idx]);
            events.push(["UPDATE", rows[idx], old]);
          } else {
            const row = this.withDefaults(raw);
            if (rows.some((r) => loose(r.id, row.id))) {
              return this.fail(`duplicate key value violates unique constraint "${this.table}_pkey"`, "23505", 409);
            }
            rows.push(row);
            written.push(row);
            events.push(["INSERT", row, {}]);
          }
        }
        writeTable(this.table, rows);
        events.forEach(([e, n, o]) => broadcast(this.table, e, n, o));
        notifyGuestChange();
        return this.returning ? this.shape(written) : this.ok(null, null, 201);
      }

      if (this.op === "update") {
        const written: Row[] = [];
        const next = rows.map((r) => {
          if (!this.matches(r)) return r;
          const updated = { ...r, ...this.patch };
          written.push(updated);
          broadcast(this.table, "UPDATE", updated, r);
          return updated;
        });
        writeTable(this.table, next);
        if (written.length) notifyGuestChange();
        return this.returning ? this.shape(written) : this.ok(null, null, 204);
      }

      // delete
      const removed = rows.filter((r) => this.matches(r));
      writeTable(this.table, rows.filter((r) => !this.matches(r)));
      removed.forEach((r) => broadcast(this.table, "DELETE", {}, r));
      if (removed.length) notifyGuestChange();
      return this.returning ? this.shape(removed) : this.ok(null, null, 204);
    } catch (e) {
      const quota = e instanceof DOMException && /quota/i.test(e.name + e.message);
      return this.fail(
        quota
          ? "Guest storage is full. Delete some simulations or sign up to save more."
          : e instanceof Error
          ? e.message
          : "Guest storage error"
      );
    }
  }
}

export const guestDb = {
  from(table: string) {
    return new GuestQuery(table);
  },
  channel(topic: string) {
    return new GuestChannel(topic);
  },
  removeChannel(channel: GuestChannel) {
    return channel.unsubscribe();
  },
};

/** True if the guest has created anything worth keeping. */
export function guestHasWork(): boolean {
  if (typeof window === "undefined") return false;
  return ["experiments", "samples", "measures", "folders"].some((t) => readTable(t).length > 0);
}
