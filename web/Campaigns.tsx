import { useState } from "react";
import { api, errorText, useData, Wait } from "./shared";
const audiences = {
  all: "Все",
  buyers: "С покупками",
  nonbuyers: "Без покупок",
};
type Campaign = {
  code: string;
  reward: number;
  remaining: number;
  activation_limit: number;
  starts: string;
  expires: string;
  enabled: boolean;
  rules: { audience?: keyof typeof audiences };
};
export function Campaigns() {
  const [pages, page] = useState<string[]>([]),
    [busy, wait] = useState(false),
    [error, fail] = useState(""),
    [notice, notify] = useState("");
  const data = useData<Campaign[]>(
    "admin/promos?after=" + encodeURIComponent(pages.at(-1) || ""),
  );
  async function create(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget,
      fields = Object.fromEntries(new FormData(form));
    wait(true);
    fail("");
    notify("");
    try {
      const result = await api("admin/promos", {
        ...fields,
        starts: new Date(String(fields.starts)).toISOString(),
        expires: new Date(String(fields.expires)).toISOString(),
      });
      form.reset();
      page([]);
      data.reload();
      notify("Создан промокод " + result.code);
    } catch (e) {
      fail(errorText(e));
    } finally {
      wait(false);
    }
  }
  async function toggle(c: Campaign) {
    const reason = prompt("Причина изменения");
    if (!reason) return;
    wait(true);
    fail("");
    notify("");
    try {
      await api(
        "admin/promos/" + encodeURIComponent(c.code),
        { enabled: !c.enabled, reason },
        "PATCH",
      );
      data.reload();
    } catch (e) {
      fail(errorText(e));
    } finally {
      wait(false);
    }
  }
  return (
    <section>
      <h2>Промокоды</h2>
      <form onSubmit={create} className="admin-fields">
        <label>
          Код
          <input
            required
            maxLength={64}
            pattern="[A-Za-z0-9_\-]+"
            name="code"
            autoComplete="off"
          />
        </label>
        <label>
          Токены
          <input name="reward" type="number" required min={1} max={1000000} />
        </label>
        <label>
          Лимит активаций
          <input
            name="activation_limit"
            type="number"
            required
            min={1}
            max={10000000}
          />
        </label>
        <label>
          Начало
          <input required type="datetime-local" name="starts" />
        </label>
        <label>
          Окончание
          <input required type="datetime-local" name="expires" />
        </label>
        <label>
          Аудитория
          <select name="audience">
            {Object.entries(audiences).map(([v, t]) => (
              <option key={v} value={v}>
                {t}
              </option>
            ))}
          </select>
        </label>
        <label>
          Причина
          <input name="reason" required minLength={3} maxLength={240} />
        </label>
        <button disabled={busy}>Создать промокод</button>
      </form>
      {error && <p role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}
      {!data.value ? (
        <Wait {...data} />
      ) : (
        <>
          {!data.value.length && <p>Нет промокодов</p>}
          {data.value.map((c) => (
            <article key={c.code}>
              <b>
                {c.code} · +{c.reward}
              </b>
              <span>
                {audiences[c.rules.audience || "all"]} · Использовано:{" "}
                {c.activation_limit - c.remaining} из {c.activation_limit}
              </span>
              <small>
                {new Date(c.starts).toLocaleString("ru")} –{" "}
                {new Date(c.expires).toLocaleString("ru")}
              </small>
              <button disabled={busy} onClick={() => toggle(c)}>
                {c.enabled ? "Отключить" : "Включить"}
              </button>
            </article>
          ))}
          <div className="actions">
            {!!pages.length && (
              <button onClick={() => page(pages.slice(0, -1))}>Назад</button>
            )}
            {data.value.length === 50 && (
              <button onClick={() => page([...pages, data.value![49].code])}>
                Далее
              </button>
            )}
          </div>
        </>
      )}
    </section>
  );
}
