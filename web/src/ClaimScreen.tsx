// The result of one claim. While it is in review, it is also where the reviewer works.
import { useEffect, useRef, useState, type FormEvent, type SubmitEvent } from "react";
import { ApiError, json, request, usePolled, type Claim, type FindingValue, type Line } from "./api";
import { FINDINGS, STATES, date, money } from "./format";

export default function ClaimScreen({ id }: { id: string }) {
  const url = `/claims/${encodeURIComponent(id)}`;
  // Decided and refused are final; a claim in any other state can still change.
  const { data: claim, error, replace } = usePolled<Claim>(
    url,
    ({ state }) => state === "decided" || state === "refused",
  );
  const [selected, setSelected] = useState<number>();
  const seenInReview = useRef(false);
  const [decidedHere, setDecidedHere] = useState(false);
  const [conflict, setConflict] = useState(false);
  seenInReview.current ||= claim?.state === "in_review";
  const outline = useRef<HTMLDivElement>(null);
  const decision = useRef<HTMLElement>(null);
  const decided = Boolean(claim?.decision);

  useEffect(() => {
    outline.current?.scrollIntoView({ block: "nearest" });
  }, [selected]);
  // The decide form goes away with the decision; don't leave the keyboard at the top of the page.
  useEffect(() => {
    if (decided && seenInReview.current && document.activeElement === document.body) {
      decision.current?.focus();
    }
  }, [decided]);

  if (!claim) {
    return error ? <p role="alert">{error}</p> : <p>Loading…</p>;
  }
  const reviewing = claim.state === "in_review";
  const line = claim.findings.find((each) => each.line_no === selected);
  const photoName = (photoId: string) =>
    `Photo ${claim.photos.findIndex((photo) => photo.id === photoId) + 1}`;

  return (
    <>
      <h1>Claim {claim.id}</h1>
      <p role="status">
        State: <strong>{STATES[claim.state]}</strong>
      </p>
      {error && <p role="alert">{error}</p>}
      {claim.state === "failed" && <p>A technical fault stopped the assessment.</p>}
      {claim.refusal_reasons && (
        <section>
          <h2>Why it was refused</h2>
          <List items={claim.refusal_reasons} />
          <p>
            <a href="#/">Upload again</a>
          </p>
        </section>
      )}
      {seenInReview.current && claim.decision && !decidedHere && (
        <p role="alert">
          {conflict
            ? "Someone else already decided this claim."
            : "This claim was decided while you had it open."}{" "}
          The decision is shown below.
        </p>
      )}
      {claim.decision && (
        <section ref={decision} tabIndex={-1}>
          <h2>Decision</h2>
          <p>
            <strong>{claim.decision.value === "approved" ? "Approved" : "Rejected"}</strong> by the{" "}
            {claim.decision.decided_by}, {date(claim.decision.decided_at)}
          </p>
          <p className="text">{claim.decision.reason}</p>
        </section>
      )}
      {claim.recommendation && (
        <section>
          <h2>Recommendation: {claim.recommendation.value}</h2>
          <List items={claim.recommendation.reasons} />
        </section>
      )}

      {claim.findings.length > 0 && (
        <section>
          <h2>Bill</h2>
          <table>
            <thead>
              <tr>
                <th scope="col">Line (select for evidence)</th>
                <th scope="col">Amount</th>
                <th scope="col">Finding</th>
              </tr>
            </thead>
            <tbody>
              {claim.findings.map((each) => (
                <tr key={each.line_no} className={each === line ? "selected" : undefined}>
                  <td>
                    <button
                      type="button"
                      aria-pressed={each === line}
                      onClick={() => setSelected(each.line_no)}
                    >
                      {each.line_no}. <Description line={each} />
                    </button>
                  </td>
                  <td>{money(each.amount_paise)}</td>
                  <td>
                    <Finding line={each} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <dl>
            <dt>Tax</dt>
            <dd>{money(claim.tax_paise)}</dd>
            <dt>Discount</dt>
            <dd>{money(claim.discount_paise)}</dd>
            <dt>Printed total</dt>
            <dd>{money(claim.printed_total_paise)}</dd>
          </dl>
        </section>
      )}

      <div aria-live="polite">
        {line && (
          <section>
            <h2>Line {line.line_no}</h2>
            <Evidence line={line} lines={claim.findings} photoName={photoName} />
            {reviewing && (
              <Correct key={line.line_no} url={url} line={line} claim={claim} onSaved={replace} />
            )}
          </section>
        )}
      </div>

      <section>
        <h2>Photos</h2>
        <div className="photos">
          {claim.photos.map((photo) => {
            const area = line?.evidence.photo_area;
            return (
              <figure key={photo.id}>
                <div className="photo">
                  <img src={`/photos/${photo.id}`} alt={photoName(photo.id)} />
                  {area?.photo_id === photo.id && (
                    <div
                      ref={outline}
                      className="area"
                      role="img"
                      aria-label={`Area behind line ${line?.line_no}`}
                      style={{
                        left: percent(area.x),
                        top: percent(area.y),
                        width: percent(area.width),
                        height: percent(area.height),
                      }}
                    />
                  )}
                </div>
                <figcaption>{photoName(photo.id)}</figcaption>
              </figure>
            );
          })}
        </div>
      </section>

      {claim.reused_photos.length > 0 && (
        <section>
          <h2>Reused photos</h2>
          {claim.reused_photos.map((reused) => (
            <div
              key={reused.photo_id}
              role="group"
              aria-label={`${photoName(reused.photo_id)} is reused`}
              className="photos"
            >
              <figure>
                <img src={`/photos/${reused.photo_id}`} alt={photoName(reused.photo_id)} />
                <figcaption>{photoName(reused.photo_id)} of this claim</figcaption>
              </figure>
              <figure>
                <img src={`/photos/${reused.original_photo_id}`} alt="Original photo" />
                <figcaption>Original, from another claim</figcaption>
              </figure>
            </div>
          ))}
        </section>
      )}

      {reviewing && (
        <Decide
          url={url}
          onDecided={replace}
          setDecidedHere={setDecidedHere}
          onConflict={() => setConflict(true)}
        />
      )}
    </>
  );
}

const percent = (fraction: number) => `${+(fraction * 100).toFixed(2)}%`;

const List = ({ items }: { items: string[] }) => (
  <ul>
    {items.map((item) => (
      <li key={item}>{item}</li>
    ))}
  </ul>
);

// Bill text is untrusted. React shows it as text; never render it as HTML.
const Description = ({ line }: { line: Line }) =>
  line.description === null ? (
    <span className="unreadable">Unreadable</span>
  ) : (
    <span className="text">{line.description}</span>
  );

/** The finding and link that stand: the reviewer's correction, if there is one. */
const current = (line: Line) =>
  line.correction ?? {
    finding: line.finding,
    linked_line_no: line.evidence.linked_line_no,
  };

function Finding({ line }: { line: Line }) {
  return (
    <>
      <strong>{FINDINGS[current(line).finding]}</strong>
      {line.correction && <div>Corrected from {FINDINGS[line.finding]}</div>}
      {line.disputed && <div>Disputed</div>}
      {line.before_opus && <div>Before the Opus re-check: {FINDINGS[line.before_opus]}</div>}
    </>
  );
}

function Evidence(props: { line: Line; lines: Line[]; photoName: (id: string) => string }) {
  const { line, lines, photoName } = props;
  const { photo_area } = line.evidence;
  const linked = lines.find((each) => each.line_no === current(line).linked_line_no);
  return (
    <>
      {linked && (
        <p>
          Linked to line {linked.line_no}: <Description line={linked} />
        </p>
      )}
      {photo_area && <p>Outlined on {photoName(photo_area.photo_id).toLowerCase()} below.</p>}
      {!linked && !photo_area && <p>No photo area was found for this line.</p>}
    </>
  );
}

function Correct(props: {
  url: string;
  line: Line;
  claim: Claim;
  onSaved: (claim: Claim) => void;
}) {
  const { url, line, claim, onSaved } = props;
  const standing = current(line);
  const targets = claim.findings.filter(
    (each) => each !== line && current(each).finding === "supported",
  );
  const [finding, setFinding] = useState<FindingValue>(standing.finding);
  const [target, setTarget] = useState(standing.linked_line_no);
  const [error, setError] = useState<string>();
  const [saving, setSaving] = useState(false);
  const linkedTo = targets.some((each) => each.line_no === target) ? target : null;

  // A correction made elsewhere arrives by polling; show it rather than save over it unseen.
  useEffect(() => {
    setFinding(standing.finding);
    setTarget(standing.linked_line_no);
  }, [standing.finding, standing.linked_line_no]);

  async function save(event: FormEvent) {
    event.preventDefault();
    if (saving) return;
    setSaving(true);
    setError(undefined);
    try {
      const body = { finding, linked_line_no: finding === "linked" ? linkedTo : null };
      onSaved(await request(`${url}/findings/${line.line_no}/correction`, json("PUT", body)));
    } catch (failure) {
      setError((failure as Error).message);
    }
    setSaving(false);
  }

  return (
    <form onSubmit={save}>
      <label>
        Correct finding
        <select value={finding} onChange={(e) => setFinding(e.target.value as FindingValue)}>
          {Object.entries(FINDINGS).map(([value, name]) => (
            <option key={value} value={value}>
              {name}
            </option>
          ))}
        </select>
      </label>
      {finding === "linked" && (
        <label>
          Linked to
          <select
            required
            value={linkedTo ?? ""}
            onChange={(e) => setTarget(Number(e.target.value))}
          >
            <option value="" disabled>
              Choose a supported line
            </option>
            {targets.map((each) => (
              <option key={each.line_no} value={each.line_no}>
                Line {each.line_no}: {each.description ?? "Unreadable"}
              </option>
            ))}
          </select>
        </label>
      )}
      <button aria-disabled={saving}>Save correction</button>
      {error && <p role="alert">{error}</p>}
    </form>
  );
}

function Decide(props: {
  url: string;
  onDecided: (claim: Claim) => void;
  setDecidedHere: (mine: boolean) => void;
  onConflict: () => void;
}) {
  const { url, onDecided, setDecidedHere, onConflict } = props;
  const [error, setError] = useState<string>();
  const [sending, setSending] = useState(false);

  async function decide(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    if (sending) return;
    const { value } = event.nativeEvent.submitter as HTMLButtonElement;
    const reason = new FormData(event.currentTarget).get("reason");
    setSending(true);
    setError(undefined);
    // Set before sending, so a poll that sees the decision first does not blame someone else.
    setDecidedHere(true);
    try {
      onDecided(await request(`${url}/decision`, json("POST", { value, reason })));
    } catch (failure) {
      setDecidedHere(false);
      setError((failure as Error).message);
      // Someone got there first: show their decision.
      if (failure instanceof ApiError && failure.status === 409) {
        onConflict();
        await request<Claim>(url).then(onDecided, () => {});
      }
      setSending(false);
    }
  }

  return (
    <form onSubmit={decide}>
      <h2>Decide</h2>
      <label>
        Reason
        <textarea name="reason" required rows={3} />
      </label>
      <button value="approved" aria-disabled={sending}>
        Approve
      </button>{" "}
      <button value="rejected" aria-disabled={sending}>
        Reject
      </button>
      {error && <p role="alert">{error}</p>}
    </form>
  );
}
