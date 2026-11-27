"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { AlertTriangle, UserRound } from "lucide-react";
import { useAuth } from "../hooks/useAuth";
import { GUEST_EVENT, clearGuestData, getGuestSession, updateGuestSession } from "../utils/guest";
import { guestHasWork, readTable } from "../utils/guestDb";
import { fetchGuestQuota, getCachedGuestQuota, resumeGuestRuns, type GuestQuota } from "../utils/guestRuns";
import { importGuestData } from "../utils/guestImport";

/** Re-render on any guest session/data change in this tab. */
function useGuestTick(): number {
  const [tick, setTick] = useState(0);
  useEffect(() => {
    const on = () => setTick((t) => t + 1);
    window.addEventListener(GUEST_EVENT, on);
    return () => window.removeEventListener(GUEST_EVENT, on);
  }, []);
  return tick;
}

/**
 * Warn before the tab closes (or reloads) while a guest has unsaved work.
 * Browsers show their own generic "Leave site?" text, not a custom message,
 * and only after the user has interacted with the page; the banner carries
 * the specific warning.
 */
function useGuestUnloadWarning(enabled: boolean) {
  useEffect(() => {
    if (!enabled) return;
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      if (!getGuestSession() || !guestHasWork()) return;
      e.preventDefault();
      // Required by some browsers to trigger the dialog.
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, [enabled]);
}

function GuestBanner() {
  const tick = useGuestTick();
  const [quota, setQuota] = useState<GuestQuota | null>(() => getCachedGuestQuota());

  useEffect(() => {
    void fetchGuestQuota().then(setQuota);
  }, []);
  useEffect(() => {
    setQuota(getCachedGuestQuota());
  }, [tick]);

  const hasWork = guestHasWork();

  return (
    <div className="w-full bg-amber-50 border-b border-amber-200 text-amber-900 px-3 py-1.5 text-xs flex flex-wrap items-center justify-center gap-x-3 gap-y-1">
      <span className="flex items-center gap-1.5">
        <AlertTriangle className="w-3.5 h-3.5 flex-shrink-0" />
        <span>
          <strong>Guest mode.</strong>{" "}
          {hasWork
            ? "Your work is saved only in this tab. Closing the tab will erase it."
            : "Nothing is saved to an account. Closing this tab erases your work."}
        </span>
      </span>
      {quota && (
        <span className="text-amber-800">
          {quota.runs_left} of {quota.max_runs} free run{quota.max_runs === 1 ? "" : "s"} left
          {" "}({quota.max_samples} personas per run)
        </span>
      )}
      <Link href="/?signup=1" className="underline font-semibold whitespace-nowrap">
        Sign up to keep it
      </Link>
    </div>
  );
}

function GuestIntroNotice() {
  const [open, setOpen] = useState(() => !getGuestSession()?.noticeSeen);
  const quota = getCachedGuestQuota();
  if (!open) return null;
  const close = () => {
    updateGuestSession({ noticeSeen: true });
    setOpen(false);
  };
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
      <div className="bg-white rounded-xl shadow-xl max-w-md w-full p-6">
        <div className="flex items-center gap-3 mb-3">
          <div className="w-9 h-9 rounded-full bg-purple-100 flex items-center justify-center">
            <UserRound className="w-5 h-5 text-[#8302AE]" />
          </div>
          <h2 className="text-lg font-semibold text-gray-900">You&apos;re trying Psycsim as a guest</h2>
        </div>
        <ul className="list-disc pl-5 space-y-1.5 text-sm text-gray-700 mb-5">
          <li>Everything you create is kept only in this browser tab. None of it is stored on our servers.</li>
          <li>
            <strong>Closing the tab or clearing your browser data erases it.</strong> Reloading the page is fine.
          </li>
          <li>
            You get {quota?.max_runs ?? 3} free simulation runs with {quota?.max_samples ?? 10} personas each.
          </li>
          <li>Sign up any time and you can save your guest work to your new account.</li>
        </ul>
        <div className="flex justify-end gap-2">
          <Link
            href="/?signup=1"
            onClick={close}
            className="px-4 py-2 text-sm rounded-lg border border-[#8302AE] text-[#8302AE] hover:bg-purple-50"
          >
            Sign up instead
          </Link>
          <button
            onClick={close}
            className="px-4 py-2 text-sm rounded-lg bg-[#8302AE] text-white hover:bg-[#6a4bc4]"
          >
            Got it
          </button>
        </div>
      </div>
    </div>
  );
}

/** Shown to a signed-in user whose tab still holds work from a guest session. */
function GuestImportModal({ userId }: { userId: string }) {
  const [counts] = useState(() => ({
    experiments: readTable("experiments").length,
    samples: readTable("samples").length,
    measures: readTable("measures").length,
  }));
  const [open, setOpen] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const discard = useCallback(() => {
    if (!confirm("Discard your guest work? This can't be undone.")) return;
    clearGuestData();
    setOpen(false);
  }, []);

  const save = useCallback(async () => {
    setBusy(true);
    setError(null);
    try {
      const result = await importGuestData(userId);
      clearGuestData();
      setOpen(false);
      if (result.warnings.length) alert(result.warnings.join("\n"));
      window.location.reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not save your guest work.");
    } finally {
      setBusy(false);
    }
  }, [userId]);

  if (!open) return null;
  const parts = [
    counts.experiments && `${counts.experiments} simulation${counts.experiments === 1 ? "" : "s"}`,
    counts.samples && `${counts.samples} sample${counts.samples === 1 ? "" : "s"}`,
    counts.measures && `${counts.measures} measure${counts.measures === 1 ? "" : "s"}`,
  ].filter(Boolean);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
      <div className="bg-white rounded-xl shadow-xl max-w-md w-full p-6">
        <h2 className="text-lg font-semibold text-gray-900 mb-2">Save your guest work?</h2>
        <p className="text-sm text-gray-700 mb-4">
          You created {parts.join(", ") || "some work"} as a guest. Save it to your account, or discard it.
        </p>
        {error && <p className="text-sm text-red-600 mb-3">{error}</p>}
        <div className="flex justify-end gap-2">
          <button
            onClick={discard}
            disabled={busy}
            className="px-4 py-2 text-sm rounded-lg border border-gray-300 text-gray-700 hover:bg-gray-50 disabled:opacity-50"
          >
            Discard
          </button>
          <button
            onClick={save}
            disabled={busy}
            className="px-4 py-2 text-sm rounded-lg bg-[#8302AE] text-white hover:bg-[#6a4bc4] disabled:opacity-50"
          >
            {busy ? "Saving…" : "Save to my account"}
          </button>
        </div>
      </div>
    </div>
  );
}

/**
 * Everything guest mode adds to the app shell: the banner, the close-tab
 * warning, the first-visit notice, resuming in-flight runs after a reload, and
 * (once signed in) the offer to import leftover guest work.
 */
export default function GuestModeLayer() {
  const { isGuest, isAuthenticated, isLoading, user } = useAuth();
  useGuestUnloadWarning(isGuest);

  useEffect(() => {
    if (isGuest) resumeGuestRuns();
  }, [isGuest]);

  if (isLoading) return null;
  if (isGuest) {
    return (
      <>
        <GuestBanner />
        <GuestIntroNotice />
      </>
    );
  }
  if (isAuthenticated && user?.user_id && guestHasWork()) {
    return <GuestImportModal userId={user.user_id} />;
  }
  return null;
}
