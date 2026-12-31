import { useState } from "react";
import { api, errorText } from "./shared";
const risks: Record<string, string> = {
  low: "Низкий",
  medium: "Средний",
  high: "Высокий",
  critical: "Критический",
};
const states: Record<string, string> = {
  review: "Требует проверки",
  safe: "Безопасно",
  violation: "Нарушение",
};
type Entry = {
  id: number;
  role: string;
  user_id: number;
  branch_id: number;
  character_id?: number;
  created_at: string;
  content: string;
  category: string;
  risk: string;
  status: string;
  fragment: string;
  message_id: number;
  explanation: string;
};
type Context = {
  messages: { id: number; role: string; content: string }[];
  decisions: { created_at: string; status: string; note: string }[];
};
function Signal({
  row,
  reason,
  refresh,
}: {
  row: Entry;
  reason: string;
  refresh: () => void;
}) {
  const [context, show] = useState<Context>(),
    [error, fail] = useState(""),
    [busy, wait] = useState(false);
  const url = "admin/signals/" + row.id;
  async function act(status?: string) {
    const note = status
      ? prompt("Внутренняя заметка и причина решения")
      : reason;
    if (!note) return;
    wait(true);
    fail("");
    try {
      if (status) {
        await api(url, { reason: note, status }, "PATCH");
        show(undefined);
        refresh();
      } else show(await api(url + "/context", { reason: note }));
    } catch (e) {
      fail(errorText(e));
    } finally {
      wait(false);
    }
  }
  return (
    <div>
      <b>
        {row.category} · {risks[row.risk]} риск · {states[row.status]}
      </b>
      <p>{row.explanation}</p>
      <blockquote>{row.fragment}</blockquote>
      <div className="actions">
        <button
          disabled={busy}
          onClick={() => (context ? show(undefined) : act())}
        >
          {context ? "Скрыть контекст" : "Контекст и решения"}
        </button>
        {Object.entries(states).map(([v, n]) => (
          <button key={v} disabled={busy} onClick={() => act(v)}>
            {n}
          </button>
        ))}
      </div>
      {context?.messages.map((m) => (
        <p key={m.id}>
          <b>
            {m.role} #{m.id}
          </b>{" "}
          {m.id === row.message_id ? <mark>{m.content}</mark> : m.content}
        </p>
      ))}
      {context?.decisions.map((n) => (
        <p key={n.created_at}>
          {new Date(n.created_at).toLocaleString("ru")} · {states[n.status]} ·{" "}
          {n.note}
        </p>
      ))}
      {error && <p role="alert">{error}</p>}
    </div>
  );
}
export function Review({ signals = false }: { signals?: boolean }) {
  const [rows, set] = useState<Entry[]>(),
    [filters, save] = useState<Record<string, string | number | null>>({}),
    [error, fail] = useState(""),
    [busy, wait] = useState(false);
  async function load(body: typeof filters, more = false) {
    wait(true);
    fail("");
    if (!more) set(undefined);
    try {
      const items = await api(
        signals ? "admin/signals/search" : "admin/conversations",
        body,
      );
      set(more ? [...(rows || []), ...items] : items);
      save(body);
    } catch (e) {
      fail(errorText(e));
    } finally {
      wait(false);
    }
  }
  function search(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const body: typeof filters = {};
    for (const [key, val] of new FormData(e.currentTarget)) {
      const v = String(val).trim();
      if (!v) {
        if (key === "status") body[key] = null;
        continue;
      }
      if (key.endsWith("_id")) {
        if (!Number.isSafeInteger(Number(v))) {
          fail("Проверьте ID");
          return;
        }
        body[key] = Number(v);
      } else
        body[key] = ["since", "until"].includes(key)
          ? new Date(v).toISOString()
          : v;
    }
    if (!signals && Object.keys(body).length < 2) {
      fail("Укажите хотя бы один фильтр");
      return;
    }
    load(body);
  }
  return (
    <section>
      <h3>{signals ? "Сигналы по сообщениям" : "Поиск по перепискам"}</h3>
      <form className="admin-fields" onSubmit={search}>
        {signals && (
          <>
            <label>
              Категория
              <input name="category" maxLength={80} />
            </label>
            <label>
              Риск
              <select name="risk">
                <option value="">Все</option>
                {Object.entries(risks).map(([v, n]) => (
                  <option key={v} value={v}>
                    {n}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Статус
              <select name="status" defaultValue="review">
                <option value="">Все</option>
                {Object.entries(states).map(([v, n]) => (
                  <option key={v} value={v}>
                    {n}
                  </option>
                ))}
              </select>
            </label>
          </>
        )}
        <label>
          Поиск по тексту
          <input name="query" maxLength={160} />
        </label>
        {[
          ["telegram_id", "Telegram ID"],
          ["user_id", "ID пользователя"],
          ["character_id", "ID персонажа"],
          ["branch_id", "ID ветки"],
        ].map(([key, title]) => (
          <label key={key}>
            {title}
            <input name={key} inputMode="numeric" pattern="[0-9]+" />
          </label>
        ))}
        <label>
          С<input type="datetime-local" name="since" />
        </label>
        <label>
          До
          <input type="datetime-local" name="until" />
        </label>
        <label>
          Причина доступа
          <input name="reason" required minLength={3} maxLength={240} />
        </label>
        <button disabled={busy}>Найти</button>
      </form>
      {error && <p role="alert">{error}</p>}
      {rows?.length === 0 && <p>Нет результатов</p>}
      {rows?.map((row) => (
        <article key={row.id}>
          <time>{new Date(row.created_at).toLocaleString("ru")}</time>
          <b>
            {row.role} · пользователь #{row.user_id} · ветка #{row.branch_id}
            {row.character_id && ` · персонаж #${row.character_id}`}
          </b>
          {signals ? (
            <Signal
              row={row}
              reason={String(filters.reason)}
              refresh={() =>
                load(
                  Object.fromEntries(
                    Object.entries(filters).filter(([k]) => k !== "before"),
                  ),
                )
              }
            />
          ) : (
            <p>{row.content}</p>
          )}
        </article>
      ))}
      {rows && rows.length > 0 && rows.length % 50 === 0 && (
        <button
          disabled={busy}
          onClick={() => load({ ...filters, before: rows.at(-1)!.id }, true)}
        >
          Ещё
        </button>
      )}
    </section>
  );
}
