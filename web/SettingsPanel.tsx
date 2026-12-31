import { useRef, useState } from "react";
import { api, errorText, useData, Wait, GenerationPolicy, t } from "./shared";
type Config = {
  generation_policy: GenerationPolicy;
  brand: string;
  age_text: string;
  age_version: string;
  terms_version: string;
  terms_url: string;
  privacy_url: string;
  support_url: string;
  start_tokens: number;
  daily_tokens: number;
  max_message: number;
  max_parallel_generations: number;
  show_relationships: boolean;
  memory_enabled: boolean;
  memory_remote_id: string;
  moderation_categories: string;
  moderation_remote_id: string;
  session_gap_minutes: number;
  net_usd_per_star: number;
  system_prompt: string;
};
const fields: {
  key: Exclude<keyof Config, "generation_policy">;
  label: string;
  kind: "text" | "url" | "number" | "flag" | "area";
}[] = [
  { key: "brand", label: "Название платформы", kind: "text" },
  { key: "age_text", label: "Текст подтверждения 18+", kind: "text" },
  { key: "age_version", label: "Версия подтверждения возраста", kind: "text" },
  { key: "terms_version", label: "Версия условий", kind: "text" },
  { key: "terms_url", label: "URL условий использования", kind: "url" },
  { key: "privacy_url", label: "URL политики конфиденциальности", kind: "url" },
  { key: "support_url", label: "URL поддержки", kind: "url" },
  { key: "start_tokens", label: "Стартовые токены", kind: "number" },
  { key: "daily_tokens", label: "Ежедневный бонус", kind: "number" },
  { key: "max_message", label: "Максимальная длина сообщения", kind: "number" },
  { key: "max_parallel_generations", label: t.parallel, kind: "number" },
  {
    key: "show_relationships",
    label: "Показывать уровни отношений",
    kind: "flag",
  },
  {
    key: "memory_enabled",
    label: "Включить фоновое обновление памяти",
    kind: "flag",
  },
  { key: "moderation_remote_id", label: "ID модели модерации", kind: "text" },
  {
    key: "moderation_categories",
    label: "Категории риска через запятую",
    kind: "text",
  },
  { key: "session_gap_minutes", label: "Порог сессии, мин.", kind: "number" },
  {
    key: "net_usd_per_star",
    label: "Чистый доход в USD за Star (0: не задан)",
    kind: "number",
  },
  { key: "memory_remote_id", label: "ID модели памяти", kind: "text" },
  { key: "system_prompt", label: "Инструкция для историй", kind: "area" },
];
type Revision = {
  id: number;
  previous: string;
  value: string;
  reason: string;
  created_at: string;
};
export function SettingsPanel({ fail }: { fail: (s: string) => void }) {
  const data = useData<Config>("admin/settings"),
    [pending, setPending] = useState(false),
    [saved, setSaved] = useState(false);
  const [cursor, page] = useState<number[]>([]),
    history = useData<Revision[]>(
      "admin/settings/prompts" +
        (cursor.length ? "?before=" + cursor.at(-1) : ""),
    );
  const config = data.value,
    promptField = useRef<HTMLTextAreaElement>(null);
  function restore(value: string) {
    if (promptField.current) {
      promptField.current.value = value;
      promptField.current.focus();
      setSaved(false);
    }
  }
  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!config || pending) return;
    const f = new FormData(e.currentTarget);
    const body: Record<string, unknown> = { reason: String(f.get("reason")) };
    const policy = { ...config.generation_policy };
    for (const k of ["initiative", "detail"] as const) {
      const minimum = Number(f.get(k + "_minimum")),
        maximum = Number(f.get(k + "_maximum")),
        value = Number(f.get(k + "_default"));
      if (minimum > value || value > maximum) {
        fail("Значение по умолчанию должно быть между минимумом и максимумом.");
        return;
      }
      policy[k] = { minimum, default: value, maximum };
    }
    for (const k of ["response_length", "style", "pace"] as const)
      policy[k] = String(f.get(k));
    if (
      (["initiative", "detail"] as const).some((k) =>
        (["minimum", "default", "maximum"] as const).some(
          (key) => policy[k][key] !== config.generation_policy[k][key],
        ),
      ) ||
      (["response_length", "style", "pace"] as const).some(
        (k) => policy[k] !== config.generation_policy[k],
      )
    )
      body.generation_policy = policy;
    for (const field of fields) {
      const value = f.get(field.key);
      const next =
        field.kind === "number"
          ? Number(value)
          : field.kind === "flag"
            ? f.has(field.key)
            : value;
      if (next !== config[field.key]) body[field.key] = next;
    }
    if (Object.keys(body).length === 1) {
      fail("Нет изменений");
      return;
    }
    setPending(true);
    fail("");
    try {
      await api("admin/settings", body, "PATCH");
      data.reload();
      page([]);
      history.reload();
      setSaved(true);
    } catch (error) {
      fail(errorText(error));
    } finally {
      setPending(false);
    }
  }
  return !config ? (
    <Wait {...data} />
  ) : (
    <>
      <form
        onSubmit={submit}
        onChange={() => setSaved(false)}
        className="platform-settings"
      >
        {fields.map(({ key, label, kind }) => (
          <label key={key}>
            {label}
            {kind === "area" ? (
              <textarea
                ref={promptField}
                name={key}
                maxLength={12000}
                defaultValue={String(config[key])}
              />
            ) : kind === "flag" ? (
              <input
                name={key}
                type="checkbox"
                defaultChecked={!!config[key]}
              />
            ) : (
              <input
                name={key}
                type={
                  kind === "url" ? "url" : kind === "number" ? "number" : "text"
                }
                step={key === "net_usd_per_star" ? "any" : undefined}
                min={
                  kind === "number"
                    ? [
                        "max_message",
                        "max_parallel_generations",
                        "session_gap_minutes",
                      ].includes(key)
                      ? 1
                      : 0
                    : undefined
                }
                required={
                  kind === "number" ||
                  ["brand", "age_text", "age_version"].includes(key)
                }
                max={key === "max_parallel_generations" ? 32 : undefined}
                maxLength={kind === "number" ? undefined : 2000}
                defaultValue={String(config[key])}
              />
            )}
          </label>
        ))}
        <section className="generation-policy">
          <h3>Параметры генерации</h3>
          {(["initiative", "detail"] as const).map((k) => (
            <fieldset key={k}>
              <legend>
                {k === "initiative" ? "Инициатива персонажа" : "Подробность"}
              </legend>
              {(["minimum", "default", "maximum"] as const).map((field) => (
                <label key={field}>
                  {
                    {
                      minimum: "Минимум",
                      default: "По умолчанию",
                      maximum: "Максимум",
                    }[field]
                  }
                  <input
                    type="number"
                    name={k + "_" + field}
                    required
                    min={1}
                    max={5}
                    defaultValue={config.generation_policy[k][field]}
                  />
                </label>
              ))}
            </fieldset>
          ))}
          <label>
            Длина ответа по умолчанию
            <select
              name="response_length"
              defaultValue={config.generation_policy.response_length}
            >
              <option value="short">Короткий</option>
              <option value="normal">Обычный</option>
              <option value="long">Развёрнутый</option>
            </select>
          </label>
          <label>
            Стиль по умолчанию
            <input
              name="style"
              maxLength={180}
              defaultValue={config.generation_policy.style}
            />
          </label>
          <label>
            Темп по умолчанию
            <input
              name="pace"
              maxLength={100}
              defaultValue={config.generation_policy.pace}
            />
          </label>
        </section>
        <label>
          Причина изменения
          <input name="reason" required minLength={3} maxLength={240} />
        </label>
        <button disabled={pending}>Сохранить настройки</button>
        {saved && <p role="status">Настройки сохранены</p>}
      </form>
      <h3>Версии инструкции</h3>
      {!history.value ? (
        <Wait {...history} />
      ) : (
        <>
          {!history.value.length && <p>Нет изменений</p>}
          {history.value.map((r) => (
            <details key={r.id}>
              <summary>
                #{r.id} · {new Date(r.created_at).toLocaleString("ru")} ·{" "}
                {r.reason}
              </summary>
              <p>{r.value || "Без инструкции"}</p>
              <button onClick={() => restore(r.value)}>Выбрать версию</button>
              <button onClick={() => restore(r.previous)}>
                Вернуть предыдущую
              </button>
            </details>
          ))}
          <div className="actions">
            {!!cursor.length && (
              <button onClick={() => page(cursor.slice(0, -1))}>Новее</button>
            )}
            {history.value.length === 20 && (
              <button onClick={() => page([...cursor, history.value![19].id])}>
                Старее
              </button>
            )}
          </div>
        </>
      )}
    </>
  );
}
