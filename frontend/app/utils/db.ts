import { supabase } from "./supabase";
import { guestDb } from "./guestDb";
import { isGuestSession } from "./guest";

/**
 * Data access for pages: the real Supabase client for signed-in users, or the
 * sessionStorage-backed guest stand-in in guest mode. Decided per call, so a
 * sign-in or "end guest session" takes effect immediately.
 *
 * Auth (`supabase.auth`) is not routed through here — import `supabase` for that.
 */
export const db = {
  from: ((table: string) =>
    isGuestSession() ? (guestDb.from(table) as any) : supabase.from(table)) as typeof supabase.from,
  channel: ((name: string) =>
    isGuestSession() ? (guestDb.channel(name) as any) : supabase.channel(name)) as typeof supabase.channel,
  removeChannel: ((channel: any) =>
    channel && typeof channel._dispatch === "function"
      ? (guestDb.removeChannel(channel) as any)
      : supabase.removeChannel(channel)) as typeof supabase.removeChannel,
};
