import { QRCodeSVG } from "qrcode.react";

export function UpiPay({ intentUrl, variant }: { intentUrl: string; variant: "intent" | "qr" }) {
  return (
    <div className="card-panel qr-box">
      {variant === "qr" ? (<>
        <QRCodeSVG value={intentUrl} size={180} />
        <span>Scan with any UPI app to pay</span>
      </>) : (
        <a className="btn" href={intentUrl}>📱 Open UPI app to pay</a>
      )}
      <small style={{ color: "#888" }}>Waiting for payment confirmation…</small>
    </div>
  );
}
