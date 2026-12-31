import { ChevronLeft, ChevronRight, RotateCw } from "lucide-react";
import { useState } from "react";
import { t, useData, Wait } from "./shared";

const labels = t.operations;
type Activity = Record<"pending" | "running" | "expired" | "failed", number>;
type Check = {
  checked_at: string;
  accounts: number;
  orders: number;
  pending: number;
  account_ids: number[];
  order_ids: string[];
  refund_ids: string[];
};
function Refresh({ reload }: { reload: () => void }) {
  return (
    <button onClick={reload} title={labels.refresh} aria-label={labels.refresh}>
      <RotateCw size={18} />
    </button>
  );
}
export function Queues() {
  const data = useData<Record<string, Activity>>("admin/queues");
  return (
    <section aria-label={labels.title}>
      <div className="actions">
        <h3>{labels.title}</h3>
        <Refresh reload={data.reload} />
      </div>
      {!data.value ? (
        <Wait {...data} />
      ) : (
        Object.entries(labels.queues).map(([id, name]) => {
          const row = data.value?.[id];
          return (
            <article key={id}>
              <b>{name}</b>
              {(["pending", "running", "expired", "failed"] as const).map(
                (key) => (
                  <span key={key}>
                    {labels.status[key]}: {row?.[key] ?? 0}
                  </span>
                ),
              )}
            </article>
          );
        })
      )}
    </section>
  );
}
type Comparison = {
  offset: number;
  checked: number;
  received: number;
  more: boolean;
  issues: {
    position: number;
    reason: keyof typeof labels.reasons;
    order_id: string | null;
  }[];
};
function StarsComparison() {
  const [offset, setOffset] = useState<number | null>(null);
  const data = useData<Comparison>(
    offset === null ? "" : "admin/payments/stars?offset=" + offset,
  );
  const page = data.value;
  if (offset === null)
    return <button onClick={() => setOffset(0)}>{labels.compare}</button>;
  if (!page) return <Wait {...data} />;
  return (
    <section aria-label={labels.compare}>
      <div className="actions">
        <button
          disabled={!offset}
          aria-label={labels.prev}
          title={labels.prev}
          onClick={() => setOffset(offset - 100)}
        >
          <ChevronLeft size={18} />
        </button>
        <b>
          {labels.page} {offset / 100 + 1}
        </b>
        <button
          disabled={!page.more}
          aria-label={labels.next}
          title={labels.next}
          onClick={() => setOffset(offset + 100)}
        >
          <ChevronRight size={18} />
        </button>
        <Refresh reload={data.reload} />
      </div>
      <p>
        {labels.invoices}: {page.checked} / {page.received} · {labels.issues}:{" "}
        {page.issues.length}
      </p>
      {page.issues.map((item) => (
        <article key={item.position}>
          <b>
            #{item.position} · {labels.reasons[item.reason]}
          </b>
          <span>{item.order_id}</span>
        </article>
      ))}
    </section>
  );
}

export function Reconciliation() {
  const data = useData<Check>("admin/payments/reconciliation");
  const result = data.value;
  return (
    <section aria-label={labels.check}>
      <div className="actions">
        <h3>{labels.check}</h3>
        <Refresh reload={data.reload} />
      </div>
      <StarsComparison />
      {!result ? (
        <Wait {...data} />
      ) : (
        <>
          <time dateTime={result.checked_at}>
            {new Date(result.checked_at).toLocaleString("ru-RU")}
          </time>
          {(
            [
              ["accounts", "account_ids"],
              ["orders", "order_ids"],
              ["pending", "refund_ids"],
            ] as const
          ).map(([field, ids]) => (
            <article key={field}>
              <b>
                {labels[field]}: {result[field]}
              </b>
              {result[field] > 0 && (
                <details>
                  <summary>{labels.keys}</summary>
                  {result[ids].map((id) => (
                    <div key={id}>{id}</div>
                  ))}
                </details>
              )}
            </article>
          ))}
        </>
      )}
    </section>
  );
}
