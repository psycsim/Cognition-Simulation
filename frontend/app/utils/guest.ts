/**
 * Guest mode ("Continue as guest"): use the app without an account.
 *
 * Everything a guest creates lives only in this tab's sessionStorage under
 * `guest:*` keys. It survives reloads (including hard refreshes) and is gone
 * when the tab closes or the user clears site data. Nothing is written to
 * Supabase; simulation runs go through the backend's /api/guest/* endpoints,
 * which keep results in memory only until the browser has saved them.
 */

export const GUEST_PREFIX = "guest:";
const SESSION_KEY = `${GUEST_PREFIX}session`;
/** Fired on window whenever a guest session starts/ends or guest data changes. */
export const GUEST_EVENT = "guest-session-change";

export interface GuestSession {
  guestId: string;
  startedAt: string;
  /** True once the "your work disappears when you close the tab" notice was shown. */
  noticeSeen?: boolean;
}

const hasWindow = () => typeof window !== "undefined";

function safeSession(): Storage | null {
  if (!hasWindow()) return null;
  try {
    return window.sessionStorage;
  } catch {
    return null;
  }
}

export function getGuestSession(): GuestSession | null {
  const store = safeSession();
  if (!store) return null;
  try {
    const raw = store.getItem(SESSION_KEY);
    return raw ? (JSON.parse(raw) as GuestSession) : null;
  } catch {
    return null;
  }
}

/** True when this tab is in guest mode (synchronous, safe during render). */
export function isGuestSession(): boolean {
  return getGuestSession() !== null;
}

export function getGuestId(): string | null {
  return getGuestSession()?.guestId ?? null;
}

function emit() {
  if (hasWindow()) window.dispatchEvent(new Event(GUEST_EVENT));
}

export function startGuestSession(): GuestSession {
  const existing = getGuestSession();
  if (existing) return existing;
  const session: GuestSession = {
    guestId: crypto.randomUUID(),
    startedAt: new Date().toISOString(),
  };
  safeSession()?.setItem(SESSION_KEY, JSON.stringify(session));
  emit();
  return session;
}

export function updateGuestSession(patch: Partial<GuestSession>) {
  const current = getGuestSession();
  if (!current) return;
  safeSession()?.setItem(SESSION_KEY, JSON.stringify({ ...current, ...patch }));
  emit();
}

/** Keys the simulation editor uses for its unsaved form state. */
const SIMULATION_DRAFT_KEYS = [
  "simulation-flow",
  "simulation-title",
  "simulation-description",
  "simulation-introduction",
  "simulation-sample",
  "simulation-sample-size",
  "simulation-model",
  "simulation-task-id",
  "simulation-pending",
  "last-loaded-modify-experiment-id",
  "samples_expandedFolders",
  "measures_expandedRows",
  "measures_expandedFolders",
  "dashboard_expandedRows",
  "dashboard_expandedFolders",
];

/** Remove all guest data from this tab. `keepSession` keeps guest mode on. */
export function clearGuestData({ keepSession = false }: { keepSession?: boolean } = {}) {
  const store = safeSession();
  if (!store) return;
  const toRemove: string[] = [];
  for (let i = 0; i < store.length; i++) {
    const key = store.key(i);
    if (!key) continue;
    if (key.startsWith(GUEST_PREFIX) && !(keepSession && key === SESSION_KEY)) toRemove.push(key);
  }
  toRemove.forEach((k) => store.removeItem(k));
  SIMULATION_DRAFT_KEYS.forEach((k) => store.removeItem(k));
  emit();
}

/** End guest mode and wipe everything the guest created. */
export function endGuestSession() {
  clearGuestData();
}

/**
 * Called when the user signs in: data access switches to their account right
 * away, but the guest's tables stay in this tab so they can be imported (see
 * GuestImportModal) or discarded.
 */
export function leaveGuestMode() {
  const store = safeSession();
  if (!store || !store.getItem(SESSION_KEY)) return;
  store.removeItem(SESSION_KEY);
  emit();
}

/**
 * Browser storage for per-user UI state (the simulation editor's unsaved
 * form, expanded folders, ...): sessionStorage for guests so it disappears
 * with the tab, localStorage for signed-in users (unchanged behaviour).
 */
export function userStorage(): Storage {
  if (isGuestSession()) {
    const s = safeSession();
    if (s) return s;
  }
  return window.localStorage;
}

export { emit as notifyGuestChange };
