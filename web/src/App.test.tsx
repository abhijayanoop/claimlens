// The screens against a fake of the API. The JSON here has the shape the real API returns.
import { act, cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import App from "./App";
import type { Claim } from "./api";

const AREA = { photo_id: "p1", x: 0.2, y: 0.5, width: 0.4, height: 0.25 };

function claim(changes: Partial<Claim> = {}): Claim {
  return {
    id: "c1",
    state: "in_review",
    submitted_at: "2026-12-26T10:00:00Z",
    photos: [{ id: "p1" }, { id: "p2" }],
    reused_photos: [],
    findings: [
      line(1, "Front bumper replacement", "supported", { photo_area: AREA }),
      line(2, "Front bumper painting", "linked", { linked_line_no: 1 }),
    ],
    tax_paise: 210609,
    discount_paise: 50000,
    printed_total_paise: 1330659,
    recommendation: { value: "approve", reasons: ["The total is over the limit."] },
    refusal_reasons: null,
    decision: null,
    ...changes,
  };
}

function line(
  line_no: number,
  description: string | null,
  finding: Claim["findings"][number]["finding"],
  evidence: Partial<Claim["findings"][number]["evidence"]> = {},
): Claim["findings"][number] {
  return {
    line_no,
    description,
    amount_paise: 850000,
    finding,
    disputed: false,
    before_opus: null,
    evidence: { photo_area: null, linked_line_no: null, ...evidence },
    correction: null,
  };
}

const DECIDED = {
  state: "decided",
  decision: {
    value: "rejected",
    decided_by: "reviewer",
    reason: "Not damaged.",
    decided_at: "2026-12-26T11:00:00Z",
  },
} as const;

type Call = { method: string; url: string; init?: RequestInit };
type Reply = [status: number, body: unknown];

let calls: Call[];

/** Answers each request from `reply`, and records it. */
function api(reply: (call: Call) => Reply) {
  calls = [];
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    const call = { method: init?.method ?? "GET", url, init };
    calls.push(call);
    const [status, body] = reply(call);
    return new Response(typeof body === "string" ? body : JSON.stringify(body), { status });
  });
}

function open(hash: string) {
  window.location.hash = hash;
  render(<App />);
  return userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
}

const later = () => act(() => vi.advanceTimersByTimeAsync(6000));

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

const photo = () => new File(["x"], "photo.jpg", { type: "image/jpeg" });
const bill = () => new File(["y"], "bill.pdf", { type: "application/pdf" });

test("submits photos and a bill, then shows the new claim", async () => {
  api(({ method }) =>
    method === "POST"
      ? [202, { id: "c1", state: "submitted" }]
      : [200, claim({ state: "submitted", findings: [], recommendation: null })],
  );
  const user = open("#/");

  await user.upload(screen.getByLabelText(/photos/i), [photo(), photo()]);
  await user.upload(screen.getByLabelText(/repair bill/i), bill());
  await user.click(screen.getByRole("button", { name: "Submit claim" }));

  expect(await screen.findByText("Submitted")).toBeTruthy();
  expect(window.location.hash).toBe("#/claims/c1");
  expect(calls[0].url).toBe("/claims");
  // The test DOM puts no file contents in a form, so only the fields can be checked here.
  const form = calls[0].init?.body as FormData;
  expect([...new Set(form.keys())]).toEqual(["photos", "bill"]);
});

test("shows an upload error, and a retry of the same files cannot make a second claim", async () => {
  api(() => [415, { detail: "Photo 1 must be a JPEG or PNG file." }]);
  const user = open("#/");

  await user.upload(screen.getByLabelText(/photos/i), photo());
  await user.upload(screen.getByLabelText(/repair bill/i), bill());
  await user.click(screen.getByRole("button", { name: "Submit claim" }));
  expect((await screen.findByRole("alert")).textContent).toContain("must be a JPEG or PNG");
  await user.click(screen.getByRole("button", { name: "Submit claim" }));
  await user.upload(screen.getByLabelText(/photos/i), photo());
  await user.click(screen.getByRole("button", { name: "Submit claim" }));

  const [first, retry, changed] = calls.map(
    (call) => (call.init?.headers as Record<string, string>)["Idempotency-Key"],
  );
  expect(retry).toBe(first);
  expect(changed).not.toBe(first);
});

test("updates as the claim state changes", async () => {
  let now = claim({ state: "assessing", findings: [], recommendation: null });
  api(() => [200, now]);
  open("#/claims/c1");
  expect(await screen.findByText("Assessing")).toBeTruthy();

  now = claim();
  await later();
  expect(screen.getByText("In review")).toBeTruthy();

  now = claim({ state: "refused", refusal_reasons: ["No photo shows a car."] });
  await later();
  expect(screen.getByText("No photo shows a car.")).toBeTruthy();
});

test("selecting a line highlights its photo area, or names its linked line", async () => {
  api(() => [200, claim()]);
  const user = open("#/claims/c1");

  await user.click(await screen.findByRole("button", { name: /Front bumper replacement/ }));
  const area = screen.getByRole("img", { name: "Area behind line 1" });
  expect(area.style.left).toBe("20%");
  expect(area.style.width).toBe("40%");

  await user.tab();
  await user.keyboard("{Enter}");
  expect(screen.queryByRole("img", { name: /Area behind/ })).toBeNull();
  expect(document.body.textContent).toContain("Linked to line 1: Front bumper replacement");
});

test("shows findings and disputes in words, and marks unreadable fields", async () => {
  api(() => [
    200,
    claim({
      findings: [{ ...line(1, null, "unexplained"), amount_paise: null, disputed: true }],
      tax_paise: null,
    }),
  ]);
  open("#/claims/c1");

  const row = (await screen.findByRole("button", { name: /^1\./ })).closest("tr")!;
  expect(row.textContent).toContain("Unexplained");
  expect(row.textContent).toContain("Disputed");
  expect(within(row).getAllByText("Unreadable")).toHaveLength(2);
  expect(screen.getByText("Tax").nextSibling?.textContent).toBe("Unreadable");
});

test("shows bill text as plain text", async () => {
  const text = '<img src=x onerror="alert(1)">';
  api(() => [200, claim({ findings: [line(1, text, "unexplained")] })]);
  open("#/claims/c1");

  expect(await screen.findByRole("button", { name: new RegExp("onerror") })).toBeTruthy();
  expect(document.querySelector("img[onerror]")).toBeNull();
});

test("shows a reused photo beside its original", async () => {
  api(() => [200, claim({ reused_photos: [{ photo_id: "p2", original_photo_id: "old" }] })]);
  open("#/claims/c1");

  const pair = await screen.findByRole("group", { name: "Photo 2 is reused" });
  const sources = within(pair)
    .getAllByRole("img")
    .map((image) => image.getAttribute("src"));
  expect(sources).toEqual(["/photos/p2", "/photos/old"]);
});

test("the queue lists claims in review with their reasons", async () => {
  api(() => [
    200,
    [{ id: "c1", submitted_at: "2026-12-26T10:00:00Z", recommendation: claim().recommendation }],
  ]);
  open("#/queue");

  const link = await screen.findByRole("link", { name: /c1/ });
  expect(link.getAttribute("href")).toBe("#/claims/c1");
  expect(screen.getByText("The total is over the limit.")).toBeTruthy();
});

test("a reviewer corrects a finding and keeps the original in view", async () => {
  let now = claim();
  api(({ method }) => {
    if (method === "PUT") {
      const [first, second] = now.findings;
      now = claim({
        findings: [
          first,
          { ...second, correction: { finding: "unexplained", linked_line_no: null } },
        ],
      });
    }
    return [200, now];
  });
  const user = open("#/claims/c1");

  await user.click(await screen.findByRole("button", { name: /painting/ }));
  await user.selectOptions(screen.getByLabelText("Correct finding"), "unexplained");
  await user.click(screen.getByRole("button", { name: "Save correction" }));

  const row = screen.getByRole("button", { name: /painting/ }).closest("tr")!;
  expect(await within(row).findByText(/Corrected from Linked/)).toBeTruthy();
  const put = calls.find((call) => call.method === "PUT")!;
  expect(put.url).toBe("/claims/c1/findings/2/correction");
  expect(JSON.parse(put.init?.body as string)).toEqual({
    finding: "unexplained",
    linked_line_no: null,
  });
});

test("a reviewer decides with a reason", async () => {
  let now = claim();
  api(({ method }) => {
    if (method === "POST") now = claim(DECIDED);
    return [200, now];
  });
  const user = open("#/claims/c1");

  await user.click(await screen.findByRole("button", { name: "Reject" }));
  expect(calls.every((call) => call.method === "GET")).toBe(true); // no reason yet
  await user.type(screen.getByLabelText("Reason"), "Not damaged.");
  await user.click(screen.getByRole("button", { name: "Reject" }));

  expect(await screen.findByText("Not damaged.")).toBeTruthy();
  const post = calls.find((call) => call.method === "POST")!;
  expect(JSON.parse(post.init?.body as string)).toEqual({
    value: "rejected",
    reason: "Not damaged.",
  });
  expect(screen.queryByText(/Someone else/)).toBeNull();
});

test("tells a reviewer whose decision came second", async () => {
  let now = claim();
  api(({ method }) => {
    if (method !== "POST") return [200, now];
    now = claim(DECIDED);
    return [409, { detail: "This claim is decided, not in review." }];
  });
  const user = open("#/claims/c1");

  await user.type(await screen.findByLabelText("Reason"), "Fine.");
  await user.click(screen.getByRole("button", { name: "Approve" }));

  expect(await screen.findByText(/Someone else already decided/)).toBeTruthy();
  expect(screen.getByText("Not damaged.")).toBeTruthy();
});

test("says a claim was decided while it was open, blaming no one", async () => {
  let now = claim();
  api(() => [200, now]);
  open("#/claims/c1");
  await screen.findByRole("button", { name: "Approve" });

  now = claim(DECIDED);
  await later();

  // A claimant watching their own claim sees this too.
  expect(screen.getByText(/decided while you had it open/)).toBeTruthy();
  expect(screen.queryByText(/Someone else/)).toBeNull();
  expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
});

test("never picks the linked line for the reviewer", async () => {
  api(() => [
    200,
    claim({
      findings: [line(1, "Bumper", "supported"), line(2, "Paint", "unexplained")],
    }),
  ]);
  const user = open("#/claims/c1");

  await user.click(await screen.findByRole("button", { name: /Paint/ }));
  await user.selectOptions(screen.getByLabelText("Correct finding"), "linked");

  const target = screen.getByLabelText("Linked to") as HTMLSelectElement;
  expect(target.value).toBe("");
  expect(target.required).toBe(true);
});

test("shows a correction made elsewhere in the form, so saving cannot undo it unseen", async () => {
  let now = claim();
  api(() => [200, now]);
  const user = open("#/claims/c1");
  await user.click(await screen.findByRole("button", { name: /painting/ }));

  const [first, second] = now.findings;
  now = claim({
    findings: [first, { ...second, correction: { finding: "unsupported", linked_line_no: null } }],
  });
  await later();

  expect((screen.getByLabelText("Correct finding") as HTMLSelectElement).value).toBe("unsupported");
});

test("keeps the keyboard's place when a decision removes the form", async () => {
  let now = claim();
  api(({ method }) => {
    if (method === "POST") now = claim(DECIDED);
    return [200, now];
  });
  const user = open("#/claims/c1");

  await user.type(await screen.findByLabelText("Reason"), "Not damaged.");
  await user.click(screen.getByRole("button", { name: "Reject" }));

  await screen.findByText("Not damaged.");
  expect(document.activeElement?.textContent).toContain("Decision");
});

test("stops asking for a claim that does not exist", async () => {
  api(() => [404, { detail: "No claim has this ID." }]);
  open("#/claims/nope");
  await screen.findByRole("alert");

  await later();

  expect(calls).toHaveLength(1);
});
