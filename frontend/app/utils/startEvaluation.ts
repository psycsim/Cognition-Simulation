import { supabase } from "./supabase";
import { backendBaseUrl } from "./credits";
import { isGuestSession } from "./guest";
import { startGuestRun, type StartRunResult } from "./guestRuns";

/**
 * Start a simulation run: `/api/evaluate` with the user's token when signed
 * in, or the in-memory guest path in guest mode. Resolves with the HTTP status
 * and parsed body; `ok` is true when the backend reported "started".
 * Throws only if a signed-in user has no session token.
 */
export async function startEvaluation(id: string, data: any): Promise<StartRunResult> {
  if (isGuestSession()) return startGuestRun(id, data);

  const {
    data: { session },
  } = await supabase.auth.getSession();
  const accessToken = session?.access_token;
  if (!accessToken) throw new Error("No Supabase access token found");

  const response = await fetch(`${backendBaseUrl()}/api/evaluate`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${accessToken}`,
    },
    body: JSON.stringify({ id, data }),
  });
  const body = await response.json().catch(() => ({}));
  return { ok: body.status === "started", status: response.status, body };
}

/** Authorization header for backend AI helpers; empty for guests (rate-limited server-side). */
export async function backendAuthHeaders(): Promise<Record<string, string>> {
  if (isGuestSession()) return {};
  const {
    data: { session },
  } = await supabase.auth.getSession();
  if (!session?.access_token) throw new Error("No Supabase access token found");
  return { Authorization: `Bearer ${session.access_token}` };
}
