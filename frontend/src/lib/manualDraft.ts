import { makeSaveKey } from "./saveKey";

const MANUAL_DRAFT_STORAGE_KEY = "chavanni:manual-event-draft-v1";

export interface ManualDraftForm {
  pan: string;
  kind: string;
  name: string;
  ticker: string;
  isin: string;
  event_type: string;
  trade_date: string;
  quantity: string;
  price: string;
  amount: string;
  fees: string;
  employee_amount: string;
  employer_amount: string;
  taxable_corpus: string;
  account_id: string;
  account_external_id: string;
  fd_reference: string;
  fd_rate_pct: string;
  fd_maturity_date: string;
}

export interface ManualDraftState {
  form: ManualDraftForm;
  saveKey: string;
}

function hasDraftContent(form: ManualDraftForm): boolean {
  return Boolean(
    form.name.trim() ||
      form.isin.trim() ||
      form.ticker.trim() ||
      form.price.trim() ||
      form.amount.trim() ||
      form.employee_amount.trim() ||
      form.employer_amount.trim() ||
      form.taxable_corpus.trim() ||
      form.fd_reference.trim() ||
      form.account_external_id.trim()
  );
}

export function readManualEventDraft(): ManualDraftState | null {
  try {
    if (typeof window === "undefined" || !window.sessionStorage) return null;
    const raw = window.sessionStorage.getItem(MANUAL_DRAFT_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<ManualDraftState> | null;
    if (!parsed || typeof parsed !== "object" || !parsed.form || typeof parsed.form !== "object") {
      return null;
    }
    return {
      form: parsed.form as ManualDraftForm,
      saveKey: typeof parsed.saveKey === "string" && parsed.saveKey ? parsed.saveKey : makeSaveKey(),
    };
  } catch {
    return null;
  }
}

export function hasManualEventDraft(): boolean {
  const draft = readManualEventDraft();
  return draft !== null && hasDraftContent(draft.form);
}

export function clearManualEventDraft(): void {
  try {
    if (typeof window !== "undefined" && window.sessionStorage) {
      window.sessionStorage.removeItem(MANUAL_DRAFT_STORAGE_KEY);
    }
  } catch {
    // Ignore storage failures.
  }
}

export function writeManualEventDraft(draft: ManualDraftState): void {
  try {
    if (typeof window === "undefined" || !window.sessionStorage) return;
    if (!hasDraftContent(draft.form)) {
      window.sessionStorage.removeItem(MANUAL_DRAFT_STORAGE_KEY);
      return;
    }
    window.sessionStorage.setItem(MANUAL_DRAFT_STORAGE_KEY, JSON.stringify(draft));
  } catch {
    // Ignore storage quota/availability failures.
  }
}
