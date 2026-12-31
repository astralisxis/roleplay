import { useState } from "react";
import { useData, Wait } from "./shared";
const tabs = {
  payments: "Платежи",
  tokens: "Токены",
  chats: "Чаты",
  reports: "Жалобы",
  violations: "Нарушения",
  actions: "Блокировки и действия",
};
const labels: Record<string, string> = {
  id: "№",
  status: "Статус",
  amount: "Сумма",
  tokens: "Токены",
  paid_at: "Оплата",
  refunded_at: "Возврат",
  kind: "Тип",
  reason: "Причина",
  character_id: "Персонаж",
  branches: "Ветки",
  comment_id: "Комментарий",
  submitted: "Подал сам",
  decision: "Решение",
  risk: "Риск",
  category: "Категория",
  branch_id: "Ветка",
  action: "Действие",
  created_at: "Дата",
};
export function AccountHistory({ uid }: { uid: number }) {
  const [tab, choose] = useState("payments"),
    [offset, page] = useState(0);
  const d = useData<{
    items: Record<string, string | number | boolean>[];
    has_more: boolean;
  }>("admin/users/" + uid + "/history/" + tab + "?offset=" + offset);
  return (
    <section className="account-history">
      <div className="actions">
        {Object.entries(tabs).map(([v, n]) => (
          <button
            key={v}
            aria-pressed={tab === v}
            onClick={() => {
              choose(v);
              page(0);
            }}
          >
            {n}
          </button>
        ))}
      </div>
      {!d.value ? (
        <Wait {...d} />
      ) : (
        <>
          {!d.value.items.length && <p>Нет записей</p>}
          {d.value.items.map((r) => (
            <div key={String(r.id)} className="actions">
              {Object.entries(r).map(
                ([k, v]) =>
                  v != null && (
                    <span key={k}>
                      <b>{labels[k] || k}:</b>{" "}
                      {k.endsWith("_at")
                        ? new Date(String(v)).toLocaleString("ru")
                        : typeof v === "boolean"
                          ? v
                            ? "Да"
                            : "Нет"
                          : String(v)}
                      {k === "amount" && tab === "payments" ? " Stars" : ""}
                    </span>
                  ),
              )}
            </div>
          ))}
          <div className="actions">
            {offset > 0 && (
              <button onClick={() => page(offset - 50)}>Назад</button>
            )}
            {d.value.has_more && (
              <button onClick={() => page(offset + 50)}>Далее</button>
            )}
          </div>
        </>
      )}
    </section>
  );
}
