import { useEffect, useState } from "react";
import ClaimScreen from "./ClaimScreen";
import Queue from "./Queue";
import Submit from "./Submit";

/** The screen is in the URL's hash, so a reload keeps it and the server needs no routes. */
export default function App() {
  const [hash, setHash] = useState(window.location.hash);
  useEffect(() => {
    const changed = () => {
      setHash(window.location.hash);
      // A keyboard or screen reader user starts the new screen from its top.
      document.querySelector("main")?.focus();
    };
    window.addEventListener("hashchange", changed);
    return () => window.removeEventListener("hashchange", changed);
  }, []);

  const id = hash.match(/^#\/claims\/(.+)$/)?.[1];
  return (
    <>
      <nav>
        <a href="#/">Submit a claim</a>
        <a href="#/queue">Review queue</a>
      </nav>
      <main tabIndex={-1}>
        {id ? <ClaimScreen key={id} id={id} /> : hash === "#/queue" ? <Queue /> : <Submit />}
      </main>
    </>
  );
}
