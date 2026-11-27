/**
 * Guest simulation runs. The backend keeps a guest run's progress and result
 * in memory only; this module starts runs, mirrors their progress into the
 * guest's local `experiments` rows (so the normal realtime hooks/pages just
 * work), saves the finished result locally, and tells the backend to forget it.
 */

import { backendBaseUrl } from "./credits";
import { getGuestId, isGuestSession, GUEST_PREFIX, notifyGuestChange } from "./guest";
import { guestDb, readTable } from "./guestDb";
import { toast } from "sonner";

const POLL_MS = 2000;
const QUOTA_KEY = `${GUEST_PREFIX}quota`;

export interface GuestQuota {
  runs_left: number;
  max_runs: number;
  max_samples: number;
  max_steps: number;
  model: string;
  ai_calls_left: number;
}

export function getCachedGuestQuota(): GuestQuota | null {
  try {
    const raw = window.sessionStorage.getItem(QUOTA_KEY);
    return raw ? (JSON.parse(raw) as GuestQuota) : null;
  } catch {
    return null;
  }
}

function cacheQuota(body: any) {
  if (!body || typeof body.runs_left !== "number") return;
  const quota: GuestQuota = {
    runs_left: body.runs_left,
    max_runs: body.max_runs,
    max_samples: body.max_samples,
    max_steps: body.max_steps,
    model: body.model,
    ai_calls_left: body.ai_calls_left,
  };
  try {
    window.sessionStorage.setItem(QUOTA_KEY, JSON.stringify(quota));
    notifyGuestChange();
  } catch {
    /* ignore */
  }
}

export async function fetchGuestQuota(): Promise<GuestQuota | null> {
  const guestId = getGuestId();
  if (!guestId) return null;
  try {
    const res = await fetch(`${backendBaseUrl()}/api/guest/quota?guest_id=${encodeURIComponent(guestId)}`);
    if (!res.ok) return getCachedGuestQuota();
    const body = await res.json();
    cacheQuota(body);
    return getCachedGuestQuota();
  } catch {
    return getCachedGuestQuota();
  }
}

export interface StartRunResult {
  ok: boolean;
  status: number;
  body: any;
}

/** Start a guest run. Mirrors what the backend does for signed-in runs: a
 *  "Started" experiments row (replacing a draft with the same id, keeping its
 *  folder), then progress updates until Completed/Failed. */
export async function startGuestRun(id: string, data: any): Promise<StartRunResult> {
  const guestId = getGuestId();
  if (!guestId) return { ok: false, status: 401, body: { status: "error", message: "Guest session missing." } };

  const runData = { ...data, user_id: guestId };
  const res = await fetch(`${backendBaseUrl()}/api/guest/evaluate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ id, guest_id: guestId, data: runData }),
  });
  const body = await res.json().catch(() => ({}));
  cacheQuota(body);
  if (!res.ok || body.status !== "started") {
    return { ok: false, status: res.status, body };
  }

  const existing = await guestDb.from("experiments").select("id, folder_id").eq("experiment_id", id);
  const folderId = existing.data?.[0]?.folder_id ?? null;
  if (existing.data?.length) {
    await guestDb.from("experiments").delete().eq("experiment_id", id);
  }
  await guestDb.from("experiments").insert({
    experiment_id: id,
    progress: 0,
    status: "Started",
    sample_name: runData.sample?.name ?? "",
    user_id: guestId,
    simulation_name: runData.title,
    experiment_data: runData,
    model: body.model || runData.model,
    ...(folderId ? { folder_id: folderId } : {}),
  });

  pollRun(id);
  return { ok: true, status: res.status, body };
}

const activePolls = new Set<string>();

async function setRow(id: string, patch: Record<string, any>) {
  await guestDb.from("experiments").update(patch).eq("experiment_id", id);
}

function pollRun(id: string) {
  if (activePolls.has(id)) return;
  activePolls.add(id);

  const tick = async () => {
    const guestId = getGuestId();
    const row = readTable("experiments").find((r) => r.experiment_id === id);
    // Session ended, or the run was deleted locally: stop and let the server forget it.
    if (!guestId || !isGuestSession() || !row) {
      activePolls.delete(id);
      if (guestId) void discard(id, guestId);
      return;
    }
    try {
      const res = await fetch(
        `${backendBaseUrl()}/api/guest/progress?task_id=${encodeURIComponent(id)}&guest_id=${encodeURIComponent(guestId)}`
      );
      if (res.status === 404) {
        // Server restarted or the run expired before we collected it.
        await setRow(id, { status: "Failed" });
        activePolls.delete(id);
        return;
      }
      const body = await res.json().catch(() => null);
      const p = body?.progress;
      if (p) {
        if (p.status === "Completed" && p.url) {
          if (Array.isArray(p.personas) && row.experiment_data?.sample?.id) {
            await guestDb.from("samples").update({ persona: p.personas }).eq("id", row.experiment_data.sample.id);
          }
          // Write url first so listeners that react to "Completed" can use it.
          await setRow(id, { url: p.url, progress: 90 });
          await setRow(id, { progress: 100, status: "Completed" });
          activePolls.delete(id);
          void discard(id, guestId);
          remindOnce();
          return;
        }
        if (p.status === "Failed") {
          await setRow(id, { status: "Failed" });
          activePolls.delete(id);
          void discard(id, guestId);
          return;
        }
        if (typeof p.progress === "number" && p.progress !== row.progress) {
          await setRow(id, { progress: p.progress });
        }
      }
    } catch {
      // Network blip: keep polling.
    }
    setTimeout(tick, POLL_MS);
  };
  setTimeout(tick, POLL_MS);
}

const REMINDED_KEY = `${GUEST_PREFIX}reminded`;

/** After the first finished guest run, remind them where their results live. */
function remindOnce() {
  try {
    if (window.sessionStorage.getItem(REMINDED_KEY)) return;
    window.sessionStorage.setItem(REMINDED_KEY, "1");
  } catch {
    return;
  }
  toast.message("Your results are only in this tab", {
    description: "Download them or sign up to keep them. Closing the tab erases everything from your guest session.",
    duration: 10000,
    action: { label: "Sign up", onClick: () => (window.location.href = "/?signup=1") },
  });
}

async function discard(id: string, guestId: string) {
  try {
    await fetch(`${backendBaseUrl()}/api/guest/discard`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ task_id: id, guest_id: guestId }),
    });
  } catch {
    /* the server's TTL cleans up anyway */
  }
}

/** After a reload, keep following any guest runs that were still in progress. */
export function resumeGuestRuns() {
  if (!isGuestSession()) return;
  readTable("experiments")
    .filter((r) => r.status === "Started")
    .forEach((r) => pollRun(r.experiment_id));
}
