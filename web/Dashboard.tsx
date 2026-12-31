import { useState } from "react";
import { Queues } from "./Operations";
import { api, errorText, useData, Wait, t } from "./shared";
const names: Record<string, string> = {
  total_users: "Всего пользователей",
  registrations: "Регистрации",
  messages: "Сообщения",
  answers: "Ответы",
  failures: "Ошибки генерации",
  chats: "Новые чаты",
  branches: "Новые ветки",
  ai_model_cost: "Расходы на ответы AI",
  media_cost: "Расходы на медиа",
  service_cost: t.serviceCost,
  unpriced_services: t.serviceUnknown,
  infrastructure_cost: "Инфраструктура, USD",
  infrastructure_days: "Дней с учётом инфраструктуры",
  dau: "Активные за сутки",
  wau: "Активные за неделю",
  mau: "Активные за месяц",
  gross_xtr: "Получено Stars",
  refunds_xtr: "Возвращено Stars",
  paying_users: "Плательщики",
  tokens_purchased: "Куплено токенов",
  avg_generation_seconds: "Среднее время ответа, сек.",
  spent: "Потрачено токенов",
  active_users: "Активные за период",
  sessions: "Сессии",
  session_seconds: "Средняя сессия, сек.",
  messages_per_user: "Сообщений на активного",
  d1: "Удержание D1, %",
  d7: "Удержание D7, %",
  d30: "Удержание D30, %",
  first_chat: "Регистрация в чат, %",
  first_purchase: "Бонус в покупку, %",
  tokens_refunded: "Отозвано при возврате",
  granted: "Начислено",
  cancelled: "Отмены",
  success_pct: "Успешные генерации, %",
  missing_cost: "Ответы без цены",
  cost_per_answer: "Стоимость ответа",
  net_xtr: "Stars за вычетом возвратов",
  net_usd: "Чистые поступления, USD",
  margin_usd: "Расчётная маржа, USD",
  unpriced_media: "Медиа без цены",
  unpriced_jobs: "Генерации без цены",
  active: "Активные за день",
  purchases: "Покупки",
  cost: "Расходы на ответы AI",
};
type Report = {
  infrastructure: {
    day: string;
    revision: number;
    amount: number | string;
    reason: string;
  }[];
  net_usd_per_star: number | null;
  metrics: Record<string, number | null>;
  series: Record<string, number | string | null>[];
  models: {
    id: number;
    name: string;
    provider: string;
    answers: number;
    margin_usd: number | null;
    cost: number | null;
    failures: number;
    retries: number;
    estimated: number;
    unpriced: number;
  }[];
  services: {
    service: keyof typeof t.services;
    model: string;
    requests: number;
    failures: number;
    latency_ms: number;
    cost: number | null;
    estimated: number;
    unpriced: number;
  }[];
  media: {
    kind: string;
    provider: string;
    cost: number | null;
    requests: number;
  }[];
  popular: { kind: string; name: string; launches: number }[];
};
const fmt = (x: unknown) =>
  x == null
    ? "Нет данных"
    : Number(x).toLocaleString("ru", { maximumFractionDigits: 9 });
const iso = (date: Date) => date.toISOString().slice(0, 10);
function Infrastructure({
  report,
  reload,
}: {
  report: Report;
  reload: () => void;
}) {
  const first = String(report.series[0].day),
    last = String(report.series[report.series.length - 1].day);
  const [day, choose] = useState(last),
    [error, fail] = useState(""),
    [busy, setBusy] = useState(false);
  const item = report.infrastructure.find((row) => row.day === day);
  return (
    <section>
      <h3>Инфраструктура</h3>
      <p>
        В общую маржу входят только внесённые расходы. Учтено дней:{" "}
        {report.infrastructure.length} из {report.series.length}.
      </p>
      <form
        className="actions"
        onSubmit={async (e) => {
          e.preventDefault();
          const form = new FormData(e.currentTarget);
          setBusy(true);
          fail("");
          try {
            await api(
              "admin/analytics/infrastructure",
              {
                day,
                amount: form.get("amount"),
                reason: form.get("reason"),
                revision: item?.revision ?? 0,
              },
              "PUT",
            );
            reload();
          } catch (err) {
            fail(errorText(err));
          } finally {
            setBusy(false);
          }
        }}
      >
        <label>
          Дата расхода · UTC
          <input
            type="date"
            required
            min={first}
            max={last}
            disabled={busy}
            value={day}
            onChange={(e) => {
              choose(e.target.value);
              fail("");
            }}
          />
        </label>
        <label>
          Итого за день, USD
          <input
            key={day}
            name="amount"
            type="number"
            required
            min="0"
            max="9999999999.999999"
            step="0.000001"
            disabled={busy}
            defaultValue={item?.amount}
          />
        </label>
        <label>
          Основание
          <input
            key={day}
            name="reason"
            required
            minLength={3}
            maxLength={240}
            disabled={busy}
          />
        </label>
        <button disabled={busy}>
          {item ? "Изменить расход" : "Внести расход"}
        </button>
      </form>
      {error && (
        <div role="alert">
          {error} <button onClick={reload}>Обновить данные</button>
        </div>
      )}
      {report.infrastructure.length > 0 && (
        <details>
          <summary>Учтённые расходы</summary>
          {report.infrastructure.map((row) => (
            <article key={row.day}>
              <b>
                {row.day} · {fmt(row.amount)} USD
              </b>
              <span>
                {row.reason} · Версия {row.revision}
              </span>
              <button
                disabled={busy}
                onClick={() => {
                  choose(row.day);
                  fail("");
                }}
              >
                Выбрать дату
              </button>
            </article>
          ))}
        </details>
      )}
    </section>
  );
}
export function Dashboard() {
  const [period, choose] = useState("7"),
    [custom, apply] = useState(""),
    [key, select] = useState("active");
  const yesterday = iso(new Date(Date.now() - 86400000));
  const query =
    period === "custom"
      ? custom
      : period === "yesterday"
        ? "days=1&until=" + yesterday
        : "days=" + period;
  const d = useData<Report>(
      query ? "admin/analytics?detail=true&" + query : "",
    ),
    r = d.value;
  const values = r?.series.map((row) => Number(row[key])) || [];
  const high = Math.max(0, ...values),
    low = Math.min(0, ...values);
  const unit = 100 / (high - low || 1);
  return (
    <section>
      <h2>Аналитика</h2>
      <div className="actions">
        <label>
          Период · UTC
          <select value={period} onChange={(e) => choose(e.target.value)}>
            {[
              ["1", "Сегодня"],
              ["yesterday", "Вчера"],
              ["7", "7 дней"],
              ["30", "30 дней"],
              ["90", "90 дней"],
              ["365", "Год"],
              ["custom", "Свои даты"],
            ].map(([v, n]) => (
              <option key={v} value={v}>
                {n}
              </option>
            ))}
          </select>
        </label>
        {period === "custom" && (
          <form
            className="actions"
            onSubmit={(e) => {
              e.preventDefault();
              const f = new FormData(e.currentTarget);
              apply("since=" + f.get("since") + "&until=" + f.get("until"));
            }}
          >
            <label>
              С<input type="date" name="since" required max={iso(new Date())} />
            </label>
            <label>
              По
              <input type="date" name="until" required max={iso(new Date())} />
            </label>
            <button>Применить</button>
          </form>
        )}
        <label>
          Динамика
          <select value={key} onChange={(e) => select(e.target.value)}>
            {[
              "active",
              "registrations",
              "messages",
              "purchases",
              "gross_xtr",
              "refunds_xtr",
              "sessions",
              "net_usd",
              "margin_usd",
              "infrastructure_cost",
              "media_cost",
              "service_cost",
              "cost",
            ].map((k) => (
              <option key={k} value={k}>
                {names[k]}
              </option>
            ))}
          </select>
        </label>
      </div>
      {!query ? null : !r ? (
        <Wait {...d} />
      ) : (
        <>
          <div className="chart" role="group" aria-label={names[key]}>
            {r.series.map((row) => (
              <div
                key={String(row.day)}
                tabIndex={0}
                title={row.day + ": " + fmt(row[key])}
              >
                <span>{fmt(row[key])}</span>
                <div className="plot" aria-hidden="true">
                  <i
                    style={{
                      position: "absolute",
                      bottom: (Math.min(0, Number(row[key])) - low) * unit,
                      height: Math.abs(Number(row[key])) * unit,
                      background:
                        Number(row[key]) < 0
                          ? "var(--danger, #b64f45)"
                          : undefined,
                    }}
                  />
                  <span
                    style={{
                      position: "absolute",
                      bottom: -low * unit,
                      borderTop: "1px solid var(--muted)",
                      width: "100%",
                    }}
                  />
                </div>
                <time>{String(row.day).slice(5)}</time>
              </div>
            ))}
          </div>
          <section className="metrics">
            {Object.entries(r.metrics).map(([k, v]) => (
              <article key={k}>
                <b>{names[k] || k}</b>
                <span>{fmt(v)}</span>
              </article>
            ))}
          </section>
          <Infrastructure key={query} report={r} reload={d.reload} />
          <Queues />
          <h3>Модели и расходы</h3>
          <p>
            {r.net_usd_per_star
              ? `Расчётный курс: ${fmt(r.net_usd_per_star)} USD за Star.`
              : "В настройках не задан доход за Star."}{" "}
            Поступления после возвратов распределены по доле успешных ответов.
            Маржа моделей не включает вспомогательные запросы, медиа и
            инфраструктуру. При неизвестной стоимости запросов маржа не
            рассчитывается.
          </p>
          {!r.models.length && !r.media.length && !r.services.length && (
            <p>Нет запросов</p>
          )}
          {r.services.map((s) => (
            <article key={s.service + ":" + s.model}>
              <b>
                {t.services[s.service]} · {s.model}
              </b>
              {[
                s.requests,
                s.failures,
                s.latency_ms,
                s.cost,
                s.estimated,
                s.unpriced,
              ].map((value, i) => (
                <span key={i}>
                  {t.serviceLabels[i]}: {fmt(value)}
                </span>
              ))}
            </article>
          ))}
          {r.models.map((m) => (
            <article key={m.id + ":" + m.provider}>
              <b>
                {m.provider} · {m.name}
              </b>
              <span>
                Ответы: {m.answers} · Повторы: {m.retries} · Ошибки:{" "}
                {m.failures}
              </span>
              <span>
                Расходы: {fmt(m.cost)} · По тарифу: {m.estimated} · Без цены:{" "}
                {m.unpriced}
              </span>
              <span>Расчётная маржа, USD: {fmt(m.margin_usd)}</span>
            </article>
          ))}
          {r.media.map((m) => (
            <article key={m.kind + ":" + m.provider}>
              <b>
                {m.kind} · {m.provider}
              </b>
              <span>
                Запросы: {m.requests} · Расходы: {fmt(m.cost)}
              </span>
            </article>
          ))}
          {["character", "genre"].map((kind) => {
            const rows = r.popular.filter((x) => x.kind === kind);
            return (
              <section key={kind}>
                <h3>
                  {kind === "character" ? "Персонажи" : "Жанры"} по запускам
                </h3>
                {!rows.length && <p>Нет запусков</p>}
                {rows.map((x) => (
                  <article key={x.name}>
                    <b>{x.name}</b>
                    <meter
                      max={Number(rows[0].launches)}
                      value={Number(x.launches)}
                    />
                    <span>{x.launches}</span>
                  </article>
                ))}
              </section>
            );
          })}
        </>
      )}
    </section>
  );
}
