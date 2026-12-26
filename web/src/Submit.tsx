import { useRef, useState, type FormEvent } from "react";
import { request } from "./api";

export default function Submit() {
  const [error, setError] = useState<string>();
  const [sending, setSending] = useState(false);
  // Kept until the files change, so sending the same ones again cannot make a second claim.
  const key = useRef<string>(undefined);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (sending) return;
    const body = new FormData(event.currentTarget);
    key.current ??= crypto.randomUUID();
    setSending(true);
    setError(undefined);
    try {
      const claim = await request<{ id: string }>("/claims", {
        method: "POST",
        headers: { "Idempotency-Key": key.current },
        body,
      });
      window.location.hash = `#/claims/${claim.id}`;
    } catch (failure) {
      setError((failure as Error).message);
      setSending(false);
    }
  }

  return (
    <form
      onSubmit={submit}
      onChange={() => {
        key.current = undefined;
      }}
    >
      <h1>Submit a claim</h1>
      <label>
        Photos of the damage (1 to 10, JPEG or PNG)
        <input type="file" name="photos" accept="image/jpeg,image/png" multiple required />
      </label>
      <label>
        Repair bill (PDF, JPEG or PNG)
        <input type="file" name="bill" accept="application/pdf,image/jpeg,image/png" required />
      </label>
      <button aria-disabled={sending}>Submit claim</button>
      {sending && <p role="status">Uploading…</p>}
      {error && <p role="alert">{error}</p>}
    </form>
  );
}
