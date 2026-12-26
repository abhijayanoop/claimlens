import { usePolled, type QueuedClaim } from "./api";
import { date } from "./format";

export default function Queue() {
  const { data: claims, error } = usePolled<QueuedClaim[]>("/review-queue");
  return (
    <>
      <h1>Review queue</h1>
      {error && <p role="alert">{error}</p>}
      {!claims && !error && <p>Loading…</p>}
      {claims?.length === 0 && <p>No claim is waiting for review.</p>}
      <ul>
        {claims?.map((claim) => (
          <li key={claim.id}>
            <a href={`#/claims/${claim.id}`}>Claim {claim.id}</a>, submitted{" "}
            {date(claim.submitted_at)}. Recommends {claim.recommendation?.value}:
            <ul>
              {claim.recommendation?.reasons.map((reason) => <li key={reason}>{reason}</li>)}
            </ul>
          </li>
        ))}
      </ul>
    </>
  );
}
