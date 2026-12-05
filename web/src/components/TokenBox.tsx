import { useState } from "react";
import { token } from "../api/client";

// Researcher token entry. Kept in sessionStorage only (cleared when the tab closes).
export function TokenBox({ onChange }: { onChange: () => void }) {
  const [open, setOpen] = useState(false);
  const [value, setValue] = useState("");
  const signedIn = !!token.get();
  if (signedIn) {
    return <div className="tokenbox"><span className="badge approved">Researcher</span>
      <button onClick={() => { token.clear(); onChange(); }}>Sign out</button></div>;
  }
  return (
    <div className="tokenbox">
      {open ? (
        <form onSubmit={(e) => { e.preventDefault(); if (value.trim()) { token.set(value.trim()); setValue(""); setOpen(false); onChange(); } }}>
          <input type="password" autoComplete="off" placeholder="Researcher token" value={value} onChange={(e) => setValue(e.target.value)} />
          <button className="primary" type="submit">Use</button>
          <button type="button" onClick={() => setOpen(false)}>Close</button>
        </form>
      ) : <button onClick={() => setOpen(true)}>Researcher sign-in</button>}
    </div>
  );
}
