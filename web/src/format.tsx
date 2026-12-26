import type { ClaimState, FindingValue } from "./api";

const rupees = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" });

/** A field the bill reader could not read is marked, never guessed. */
export const money = (paise: number | null) =>
  paise === null ? <span className="unreadable">Unreadable</span> : rupees.format(paise / 100);

export const date = (iso: string) => new Date(iso).toLocaleString();

export const STATES: Record<ClaimState, string> = {
  submitted: "Submitted",
  assessing: "Assessing",
  in_review: "In review",
  decided: "Decided",
  refused: "Refused",
  failed: "Failed",
};

export const FINDINGS: Record<FindingValue, string> = {
  supported: "Supported",
  linked: "Linked",
  unsupported: "Unsupported",
  unexplained: "Unexplained",
};
