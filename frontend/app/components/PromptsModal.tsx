"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { AlertTriangle, Eye, RotateCcw, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import Spinner from "./ui/spinner";
import {
  type EditablePrompt,
  type PromptCatalog,
  type PromptOverrides,
  cleanOverrides,
  fetchPromptCatalog,
  missingVariables,
  renderTemplate,
} from "../utils/prompts";

/** A step as the preview needs it: the first path through the design. */
export interface PreviewStep {
  label: string;
  instructions: string;
  isMeasure: boolean;
}

interface PromptsModalProps {
  isOpen: boolean;
  onClose: () => void;
  overrides: PromptOverrides;
  onSave: (overrides: PromptOverrides) => void;
  readOnly?: boolean;
  /** For the preview: the study as it currently stands. */
  studyIntroduction: string;
  previewSteps: PreviewStep[];
  examplePersona: string;
}

const PREVIEW_ID = "__preview__";

const GROUPS: { key: EditablePrompt["group"]; label: string }[] = [
  { key: "participant", label: "Participant" },
  { key: "evaluator", label: "Evaluator" },
];

function RoleBadge({ role }: { role: EditablePrompt["role"] | "assistant" }) {
  const styles =
    role === "system"
      ? "bg-violet-50 text-violet-700 border-violet-200"
      : role === "user"
      ? "bg-blue-50 text-blue-700 border-blue-200"
      : "bg-gray-100 text-gray-600 border-gray-200";
  const text = role === "system" ? "System" : role === "user" ? "User" : "Model";
  return (
    <span className={`inline-flex items-center rounded border px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${styles}`}>
      {text}
    </span>
  );
}

export default function PromptsModal({
  isOpen,
  onClose,
  overrides,
  onSave,
  readOnly = false,
  studyIntroduction,
  previewSteps,
  examplePersona,
}: PromptsModalProps) {
  const [catalog, setCatalog] = useState<PromptCatalog | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [draft, setDraft] = useState<PromptOverrides>({});
  const [selectedId, setSelectedId] = useState<string>("participant_system");
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const load = useCallback(() => {
    setLoadError(null);
    fetchPromptCatalog()
      .then(setCatalog)
      .catch((err) => setLoadError(err instanceof Error ? err.message : "Could not load prompts"));
  }, []);

  // Each opening starts from the simulation's saved prompts.
  useEffect(() => {
    if (!isOpen) return;
    setDraft({ ...overrides });
    if (!catalog) load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isOpen]);

  useEffect(() => {
    if (!isOpen) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = "unset";
    };
  }, [isOpen, onClose]);

  const textOf = useCallback(
    (prompt: EditablePrompt) => (draft[prompt.id] !== undefined ? draft[prompt.id] : prompt.default),
    [draft]
  );
  const isEdited = useCallback(
    (prompt: EditablePrompt) => draft[prompt.id] !== undefined && draft[prompt.id] !== prompt.default,
    [draft]
  );

  const selected = catalog?.prompts.find((p) => p.id === selectedId) ?? null;
  const editedCount = catalog ? catalog.prompts.filter(isEdited).length : 0;
  const hasChanges = useMemo(() => {
    const a = cleanOverrides(draft, catalog);
    const b = cleanOverrides(overrides, catalog);
    return JSON.stringify(a) !== JSON.stringify(b);
  }, [draft, overrides, catalog]);

  const setText = (id: string, text: string) => setDraft((prev) => ({ ...prev, [id]: text }));
  const resetOne = (id: string) =>
    setDraft((prev) => {
      const next = { ...prev };
      delete next[id];
      return next;
    });

  const insertVariable = (name: string) => {
    if (!selected || readOnly) return;
    const token = `{{${name}}}`;
    const el = textareaRef.current;
    const current = textOf(selected);
    const start = el ? el.selectionStart : current.length;
    const end = el ? el.selectionEnd : current.length;
    const next = current.slice(0, start) + token + current.slice(end);
    setText(selected.id, next);
    requestAnimationFrame(() => {
      if (!el) return;
      el.focus();
      el.setSelectionRange(start + token.length, start + token.length);
    });
  };

  const handleSave = () => {
    onSave(cleanOverrides(draft, catalog));
    onClose();
  };

  if (!isOpen || typeof document === "undefined") return null;

  const warnings = catalog
    ? catalog.prompts
        .map((p) => ({ prompt: p, missing: missingVariables(p, textOf(p)) }))
        .filter((w) => w.missing.length > 0 || !textOf(w.prompt).trim())
    : [];

  return createPortal(
    <div className="fixed inset-0 z-[9999] flex items-center justify-center p-4" role="dialog" aria-modal="true" aria-labelledby="prompts-modal-title">
      <div className="absolute inset-0 bg-black/50" onClick={onClose} />
      <div className="relative flex h-[min(90vh,760px)] w-full max-w-5xl flex-col overflow-hidden rounded-lg bg-white shadow-xl">
        {/* Header */}
        <div className="flex items-start justify-between border-b border-gray-200 px-6 py-4">
          <div>
            <h2 id="prompts-modal-title" className="text-xl font-semibold text-gray-900">Prompts</h2>
            <p className="mt-0.5 text-sm text-gray-600">
              What the model is sent when this simulation runs.{" "}
              {readOnly ? "This simulation has already run, so its prompts can't be changed." : "Changes apply to this simulation only."}
            </p>
          </div>
          <button onClick={onClose} className="rounded-full p-1 transition-colors hover:bg-gray-100" aria-label="Close">
            <X className="h-5 w-5 text-gray-500" />
          </button>
        </div>

        {!catalog ? (
          <div className="flex flex-1 items-center justify-center">
            {loadError ? (
              <div className="text-center">
                <p className="mb-3 text-sm text-red-600">{loadError}. The server may be waking up.</p>
                <Button variant="outline" onClick={load}>Try again</Button>
              </div>
            ) : (
              <div className="flex items-center gap-3 text-gray-500">
                <Spinner size="md" />
                <span className="text-sm">Loading prompts...</span>
              </div>
            )}
          </div>
        ) : (
          <div className="flex min-h-0 flex-1">
            {/* Navigation */}
            <nav className="w-60 flex-shrink-0 overflow-y-auto border-r border-gray-200 bg-gray-50 p-3">
              {GROUPS.map((group) => (
                <div key={group.key} className="mb-4">
                  <div className="px-2 pb-1 text-[11px] font-semibold uppercase tracking-wider text-gray-500">{group.label}</div>
                  {catalog.prompts
                    .filter((p) => p.group === group.key)
                    .map((p) => {
                      const active = p.id === selectedId;
                      const warn = missingVariables(p, textOf(p)).length > 0;
                      return (
                        <button
                          key={p.id}
                          onClick={() => setSelectedId(p.id)}
                          className={`mb-0.5 flex w-full items-center justify-between gap-2 rounded-md px-2 py-1.5 text-left text-sm transition-colors ${
                            active ? "bg-white font-medium text-gray-900 shadow-sm ring-1 ring-gray-200" : "text-gray-700 hover:bg-gray-100"
                          }`}
                        >
                          <span className="truncate">{p.role === "system" ? "System prompt" : `${p.label} message`}</span>
                          <span className="flex flex-shrink-0 items-center gap-1">
                            {warn && <AlertTriangle className="h-3.5 w-3.5 text-amber-500" aria-label="Missing variable" />}
                            {isEdited(p) && <span className="h-2 w-2 rounded-full bg-blue-600" title="Edited" />}
                          </span>
                        </button>
                      );
                    })}
                </div>
              ))}
              <div className="border-t border-gray-200 pt-3">
                <button
                  onClick={() => setSelectedId(PREVIEW_ID)}
                  className={`flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm transition-colors ${
                    selectedId === PREVIEW_ID ? "bg-white font-medium text-gray-900 shadow-sm ring-1 ring-gray-200" : "text-gray-700 hover:bg-gray-100"
                  }`}
                >
                  <Eye className="h-4 w-4" />
                  Preview conversation
                </button>
              </div>
            </nav>

            {/* Editor / preview */}
            <div className="flex min-w-0 flex-1 flex-col">
              {selectedId === PREVIEW_ID || !selected ? (
                <Preview
                  catalog={catalog}
                  textOf={textOf}
                  studyIntroduction={studyIntroduction}
                  steps={previewSteps}
                  persona={examplePersona}
                />
              ) : (
                <div className="flex min-h-0 flex-1 flex-col px-6 py-4">
                  <div className="mb-1 flex items-center gap-2">
                    <h3 className="text-base font-semibold text-gray-900">{selected.label}{selected.role === "user" ? " message" : ""}</h3>
                    <RoleBadge role={selected.role} />
                    {isEdited(selected) && (
                      <span className="rounded bg-blue-50 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-blue-700">Edited</span>
                    )}
                  </div>
                  <p className="mb-3 text-sm text-gray-600">{selected.description}</p>

                  {selected.variables.length > 0 && (
                    <div className="mb-2 flex flex-wrap items-center gap-1.5 text-xs text-gray-600">
                      <span className="mr-0.5">Variables{readOnly ? "" : " (click to insert)"}:</span>
                      {selected.variables.map((v) => (
                        <button
                          key={v.name}
                          type="button"
                          onClick={() => insertVariable(v.name)}
                          disabled={readOnly}
                          title={v.description + (v.required ? " (required)" : "")}
                          className="rounded border border-gray-200 bg-gray-50 px-1.5 py-0.5 font-mono text-[11px] text-gray-800 transition-colors hover:border-blue-300 hover:bg-blue-50 disabled:cursor-default disabled:hover:border-gray-200 disabled:hover:bg-gray-50"
                        >
                          {`{{${v.name}}}`}
                        </button>
                      ))}
                    </div>
                  )}

                  <textarea
                    ref={textareaRef}
                    aria-label={selected.label}
                    value={textOf(selected)}
                    onChange={(e) => setText(selected.id, e.target.value)}
                    readOnly={readOnly}
                    spellCheck={false}
                    maxLength={catalog.max_chars}
                    className={`min-h-0 w-full flex-1 resize-none rounded-md border border-gray-200 px-3 py-2 font-mono text-[13px] leading-relaxed text-gray-800 focus:border-transparent focus:outline-none focus:ring-2 focus:ring-blue-500 ${
                      readOnly ? "bg-gray-50" : "bg-white"
                    }`}
                  />

                  <div className="mt-2 flex items-start justify-between gap-4">
                    <div className="min-w-0 text-xs">
                      {missingVariables(selected, textOf(selected)).map((v) => (
                        <p key={v.name} className="flex items-center gap-1 text-amber-700">
                          <AlertTriangle className="h-3.5 w-3.5 flex-shrink-0" />
                          <span>
                            <code className="font-mono">{`{{${v.name}}}`}</code> is missing, so the model won't see {v.description.charAt(0).toLowerCase() + v.description.slice(1)}.
                          </span>
                        </p>
                      ))}
                      {!textOf(selected).trim() && (
                        <p className="text-amber-700">An empty prompt can't be sent; the default will be used instead.</p>
                      )}
                    </div>
                    <div className="flex flex-shrink-0 items-center gap-3">
                      <span className="text-xs tabular-nums text-gray-400">
                        {textOf(selected).length.toLocaleString()} / {catalog.max_chars.toLocaleString()}
                      </span>
                      {!readOnly && (
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={() => resetOne(selected.id)}
                          disabled={!isEdited(selected)}
                          className="h-8 gap-1.5 text-xs"
                        >
                          <RotateCcw className="h-3.5 w-3.5" />
                          Reset to default
                        </Button>
                      )}
                    </div>
                  </div>
                </div>
              )}
            </div>
          </div>
        )}

        {/* Footer */}
        <div className="flex items-center justify-between gap-3 border-t border-gray-200 bg-white px-6 py-3">
          <div className="text-xs text-gray-500">
            {catalog && (editedCount === 0 ? "Using the default prompts." : `${editedCount} of ${catalog.prompts.length} prompts edited.`)}
            {catalog && warnings.length > 0 && !readOnly && (
              <span className="ml-2 text-amber-700">Check the prompts marked with a warning.</span>
            )}
          </div>
          <div className="flex items-center gap-2">
            {readOnly ? (
              <Button onClick={onClose}>Close</Button>
            ) : (
              <>
                {catalog && editedCount > 0 && (
                  <Button variant="ghost" onClick={() => setDraft({})} className="text-gray-600">
                    Reset all
                  </Button>
                )}
                <Button variant="outline" onClick={onClose}>Cancel</Button>
                <Button
                  onClick={handleSave}
                  disabled={!catalog || !hasChanges}
                  className="bg-blue-600 text-white hover:bg-blue-700 disabled:opacity-50"
                >
                  Save prompts
                </Button>
              </>
            )}
          </div>
        </div>
      </div>
    </div>,
    document.body
  );
}

/** The first persona's conversation, as it would be sent with the current prompts and design. */
function Preview({
  catalog,
  textOf,
  studyIntroduction,
  steps,
  persona,
}: {
  catalog: PromptCatalog;
  textOf: (prompt: EditablePrompt) => string;
  studyIntroduction: string;
  steps: PreviewStep[];
  persona: string;
}) {
  const byId = (id: string) => catalog.prompts.find((p) => p.id === id)!;
  const text = (id: string) => {
    const t = textOf(byId(id));
    return t.trim() ? t : byId(id).default;
  };

  type Message = { role: "system" | "user" | "assistant"; content: string; note?: string };
  const messages: Message[] = [{ role: "system", content: text("participant_system") }];
  if (studyIntroduction.trim()) {
    messages.push({
      role: "user",
      content: renderTemplate(text("study_introduction_turn"), { study_introduction: studyIntroduction.trim() }),
    });
  }
  const shown = steps.slice(0, 3);
  let opening = renderTemplate(text("persona_turn"), { persona }).trimEnd() + "\n\n";
  shown.forEach((step, index) => {
    const turn = step.isMeasure
      ? `QUESTIONNAIRE: ${step.label.toUpperCase()}\n…`
      : renderTemplate(text("step_turn"), { step_title: step.label, step_instructions: step.instructions });
    messages.push({
      role: "user",
      content: opening + turn,
      note: step.isMeasure ? "Questionnaires use a fixed format so their answers can be read back." : undefined,
    });
    opening = "";
    if (index < shown.length - 1) messages.push({ role: "assistant", content: "(the persona's answer)" });
  });
  if (shown.length === 0) {
    messages.push({
      role: "user",
      content: opening + renderTemplate(text("step_turn"), { step_title: "Your step title", step_instructions: "Your step's instructions" }),
      note: "Add steps to the design to preview them here.",
    });
  }

  return (
    <div className="min-h-0 flex-1 overflow-y-auto px-6 py-4">
      <h3 className="text-base font-semibold text-gray-900">Preview</h3>
      <p className="mb-4 text-sm text-gray-600">
        The start of one persona&apos;s run with the prompts above, using your study introduction, the first steps on one
        path, and an example persona. Unsaved edits are included.
      </p>
      <div className="space-y-3">
        {messages.map((m, i) => (
          <div
            key={i}
            className={`rounded-md border px-3 py-2 ${
              m.role === "assistant" ? "ml-10 border-dashed border-gray-200 bg-gray-50" : "border-gray-200 bg-white"
            }`}
          >
            <div className="mb-1"><RoleBadge role={m.role} /></div>
            <pre
              className={`whitespace-pre-wrap break-words font-mono text-[12px] leading-relaxed ${
                m.role === "assistant" ? "italic text-gray-400" : "text-gray-800"
              } ${m.role === "system" ? "max-h-40 overflow-y-auto" : ""}`}
            >
              {m.content}
            </pre>
            {m.note && <p className="mt-1 text-xs text-gray-500">{m.note}</p>}
          </div>
        ))}
      </div>

      <h3 className="mt-6 text-base font-semibold text-gray-900">Evaluator</h3>
      <p className="mb-3 text-sm text-gray-600">Each response is then scored in a separate request.</p>
      <div className="space-y-3">
        <div className="rounded-md border border-gray-200 bg-white px-3 py-2">
          <div className="mb-1"><RoleBadge role="system" /></div>
          <pre className="max-h-48 overflow-y-auto whitespace-pre-wrap break-words font-mono text-[12px] leading-relaxed text-gray-800">
            {text("evaluation_system")}
          </pre>
        </div>
        <div className="rounded-md border border-gray-200 bg-white px-3 py-2">
          <div className="mb-1"><RoleBadge role="user" /></div>
          <p className="text-xs italic text-gray-500">The step&apos;s measures (definitions, ranges and anchors), then the response to score.</p>
        </div>
      </div>
    </div>
  );
}
