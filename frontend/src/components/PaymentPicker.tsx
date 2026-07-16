export function PaymentPicker({ totalInr, send }: { totalInr: number; send: (t: string) => void }) {
  const methods = [
    ["💳 New card", "I'll pay with a new card"],
    ["🗂️ Saved card", "I'll pay with a saved card"],
    ["📱 UPI app", "I'll pay via UPI intent (open my UPI app)"],
    ["🔳 UPI QR", "I'll pay via UPI QR code"],
  ] as const;
  return (
    <div className="card-panel">
      <strong>Pay ₹{totalInr.toLocaleString("en-IN")} — choose a method</strong>
      <div className="method-row">
        {methods.map(([label, msg]) => (
          <button key={label} className="btn secondary" onClick={() => send(msg)}>{label}</button>
        ))}
      </div>
    </div>
  );
}
