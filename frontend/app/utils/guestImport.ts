import { supabase } from "./supabase";
import { readTable } from "./guestDb";

type Row = Record<string, any>;

/** Columns the guest store adds itself; the database generates its own. */
const LOCAL_ONLY = ["id", "created_at"];

const strip = (row: Row): Row => {
  const out = { ...row };
  LOCAL_ONLY.forEach((k) => delete out[k]);
  return out;
};

/** Replace every occurrence of the given ids anywhere inside a row (ids are uuids,
 *  so plain string replacement is unambiguous). */
function remap(row: Row, ids: Map<string, string>): Row {
  if (!ids.size) return row;
  let json = JSON.stringify(row);
  ids.forEach((to, from) => {
    if (from) json = json.split(from).join(to);
  });
  return JSON.parse(json);
}

async function uploadResult(dataUrl: string): Promise<string | null> {
  try {
    const blob = await (await fetch(dataUrl)).blob();
    const path = `llm/guest_import_${crypto.randomUUID()}.xlsx`;
    const { error } = await supabase.storage.from("llm-responses").upload(path, blob, {
      contentType: blob.type || "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    });
    if (error) throw error;
    return supabase.storage.from("llm-responses").getPublicUrl(path).data.publicUrl;
  } catch (e) {
    console.error("Could not upload guest result:", e);
    return null;
  }
}

/**
 * Copy the guest's folders, samples, measures and simulations (from this tab's
 * sessionStorage) into the signed-in user's account. Ids are remapped to the
 * new database ids and the guest id is replaced by the real user id.
 */
export async function importGuestData(userId: string): Promise<{ warnings: string[] }> {
  const warnings: string[] = [];
  const ids = new Map<string, string>();
  const guestIds = new Set<string>();
  const collect = (rows: Row[]) => rows.forEach((r) => r.user_id && guestIds.add(String(r.user_id)));

  const folders = readTable("folders");
  const samples = readTable("samples");
  const measures = readTable("measures");
  const experiments = readTable("experiments");
  [folders, samples, measures, experiments].forEach(collect);
  guestIds.forEach((g) => g !== userId && ids.set(g, userId));

  // Folders carry a client-generated folder_id, which we keep.
  for (const f of folders) {
    const { error } = await supabase.from("folders").insert(remap(strip(f), ids));
    if (error) throw new Error(`Could not save folder "${f.folder_name}": ${error.message}`);
  }

  for (const [table, rows, label] of [
    ["samples", samples, "sample"],
    ["measures", measures, "measure"],
  ] as const) {
    for (const r of rows) {
      const { data, error } = await supabase.from(table).insert(remap(strip(r), ids)).select("id").single();
      if (error || !data) throw new Error(`Could not save ${label} "${r.name ?? r.title ?? ""}": ${error?.message}`);
      ids.set(String(r.id), String(data.id));
    }
  }

  for (const e of experiments) {
    const row = remap(strip(e), ids);
    if (row.status === "Started") {
      // The run was still going when they signed in; it can't be resumed.
      row.status = "Failed";
      warnings.push(`"${row.simulation_name || "A simulation"}" was still running and was saved as failed.`);
    }
    if (typeof row.url === "string" && row.url.startsWith("data:")) {
      const uploaded = await uploadResult(row.url);
      if (uploaded) {
        row.url = uploaded;
      } else {
        row.url = null;
        if (row.status === "Completed") row.status = "Failed";
        warnings.push(`Results for "${row.simulation_name || "a simulation"}" could not be uploaded.`);
      }
    }
    const { error } = await supabase.from("experiments").insert(row);
    if (error) throw new Error(`Could not save simulation "${row.simulation_name ?? ""}": ${error.message}`);
  }

  return { warnings };
}
