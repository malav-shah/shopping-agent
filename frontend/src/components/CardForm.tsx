import { useState, type ChangeEvent, type FormEvent } from "react";
import { HttpError, payCard } from "../api";

interface Props {
  sessionId: string; orderId: string; mode: "full" | "cvv"; cardToken?: string | null;
  send: (t: string, showAsUser?: boolean) => void;
}

export function CardForm({ sessionId, orderId, mode, cardToken, send }: Props) {
  const [f, setF] = useState({ card_number: "", card_exp_month: "", card_exp_year: "",
                               name_on_card: "", card_security_code: "" });
  const [save, setSave] = useState(false);
  const [state, setState] = useState<"idle" | "submitting" | "done" | "error">("idle");
  const [errorMsg, setErrorMsg] = useState("");
  const set = (k: string) => (e: ChangeEvent<HTMLInputElement>) =>
    setF((p) => ({ ...p, [k]: e.target.value }));

  async function submit(e: FormEvent) {
    e.preventDefault();
    setState("submitting");
    const card: Record<string, string | boolean> = mode === "cvv"
      ? { card_token: cardToken!, card_security_code: f.card_security_code }
      : { ...f, save_card: save };
    try {
      await payCard({ session_id: sessionId, order_id: orderId, card });
      setState("done");
      // Card data went browser→backend only. Now nudge the agent to check the result.
      send(`Payment submitted for order ${orderId} — please check the result.`, false);
    } catch (err) {
      if (err instanceof HttpError && err.status === 409) {
        setErrorMsg("This order is no longer payable — ask the agent to check out again.");
      } else if (err instanceof HttpError && err.status === 502) {
        setErrorMsg(err.message);  // server explains why the gateway rejected it
      } else {
        setErrorMsg("Payment submission failed — try again.");
      }
      setState("error");
    }
  }

  if (state === "done") return <div className="card-panel">✅ Card submitted — checking payment…</div>;
  return (
    <form className="card-panel" onSubmit={submit}>
      <strong>{mode === "cvv" ? "Enter CVV for saved card" : "Enter card details"} (sandbox — use test cards)</strong>
      <div className="form-grid">
        {mode === "full" && (<>
          <input required placeholder="Card number" inputMode="numeric" value={f.card_number} onChange={set("card_number")} />
          <div style={{ display: "flex", gap: 8 }}>
            <input required placeholder="MM" value={f.card_exp_month} onChange={set("card_exp_month")} style={{ width: 60 }} />
            <input required placeholder="YY" value={f.card_exp_year} onChange={set("card_exp_year")} style={{ width: 60 }} />
            <input required placeholder="CVV" type="password" value={f.card_security_code} onChange={set("card_security_code")} style={{ width: 80 }} />
          </div>
          <input placeholder="Name on card" value={f.name_on_card} onChange={set("name_on_card")} />
          <label style={{ fontSize: 13 }}>
            <input type="checkbox" checked={save} onChange={(e) => setSave(e.target.checked)} /> Save this card
          </label>
        </>)}
        {mode === "cvv" && (
          <input required placeholder="CVV" type="password" value={f.card_security_code}
                 onChange={set("card_security_code")} style={{ width: 100 }} />
        )}
        <button className="btn" disabled={state === "submitting"}>
          {state === "submitting" ? "Paying…" : "Pay securely"}
        </button>
        {state === "error" && <span style={{ color: "#b91c1c" }}>{errorMsg}</span>}
      </div>
    </form>
  );
}
