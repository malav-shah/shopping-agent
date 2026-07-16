export function OrderStatusChip({ orderId, status }: { orderId: string; status: string }) {
  const cls = status === "CHARGED" ? "CHARGED" : status === "PENDING" ? "PENDING" : "failed";
  return (
    <div className="card-panel">
      Order <code>{orderId}</code>: <span className={`status-chip ${cls}`}>{status}</span>
    </div>
  );
}
