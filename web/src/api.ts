// The API as the screens see it, and the one way they call it.
import { useCallback, useEffect, useRef, useState } from "react";

export type FindingValue = "supported" | "linked" | "unsupported" | "unexplained";
export type ClaimState =
  | "submitted"
  | "assessing"
  | "in_review"
  | "decided"
  | "refused"
  | "failed";

export type PhotoArea = { photo_id: string; x: number; y: number; width: number; height: number };
export type Recommendation = { value: "approve" | "reject"; reasons: string[] };

export type Line = {
  line_no: number;
  description: string | null;
  amount_paise: number | null;
  finding: FindingValue;
  disputed: boolean;
  before_opus: FindingValue | null;
  evidence: { photo_area: PhotoArea | null; linked_line_no: number | null };
  correction: { finding: FindingValue; linked_line_no: number | null } | null;
};

export type Claim = {
  id: string;
  state: ClaimState;
  submitted_at: string;
  photos: { id: string }[];
  reused_photos: { photo_id: string; original_photo_id: string }[];
  findings: Line[];
  tax_paise: number | null;
  discount_paise: number | null;
  printed_total_paise: number | null;
  recommendation: Recommendation | null;
  refusal_reasons: string[] | null;
  decision: {
    value: "approved" | "rejected";
    decided_by: "system" | "reviewer";
    reason: string;
    decided_at: string;
  } | null;
};

export type QueuedClaim = Pick<Claim, "id" | "submitted_at" | "recommendation">;

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export async function request<T>(url: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(url, init);
  } catch {
    throw new ApiError(0, "Could not reach the server. Try again.");
  }
  if (response.ok) return response.json() as Promise<T>;
  const detail: unknown = await response.json().then(
    (body) => body.detail,
    () => undefined,
  );
  // FastAPI's own validation errors are a list; ours are a sentence.
  const message = Array.isArray(detail)
    ? detail.map((error) => `${error.loc?.at(-1)}: ${error.msg}`).join("; ")
    : typeof detail === "string"
      ? detail
      : `The request failed (${response.status}).`;
  throw new ApiError(response.status, message);
}

export const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

/** Fetches `url` again and again until `done`, so the screen follows the server. */
export function usePolled<T>(url: string, done: (data: T) => boolean = () => false) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState<string>();
  // Goes up when newer data arrives some other way, so an older answer still in flight is dropped.
  const version = useRef(0);
  const finished = useRef(done);

  useEffect(() => {
    let stopped = false;
    let timer: number;
    async function poll() {
      const asked = version.current;
      try {
        const next = await request<T>(url);
        if (stopped) return;
        if (asked === version.current) {
          setData(next);
          setError(undefined);
          if (finished.current(next)) return;
        }
      } catch (failure) {
        if (stopped) return;
        setError((failure as Error).message);
        // No such claim: asking again will not make one.
        if (failure instanceof ApiError && [404, 422].includes(failure.status)) return;
      }
      timer = window.setTimeout(poll, 2000);
    }
    void poll();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
    };
  }, [url]);

  const replace = useCallback((next: T) => {
    version.current += 1;
    setData(next);
    setError(undefined);
  }, []);

  return { data, error, replace };
}
