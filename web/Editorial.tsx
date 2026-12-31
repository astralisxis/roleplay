import { useState } from "react";
import { Hero, api, errorText, t, useData, Wait } from "./shared";
import { Pages } from "./Stories";

type Props = { hero?: Hero; reload: () => void };
const actions: Record<string, string> = {
  "character.published": "Публикация",
  "character.created": "Создание",
  "character.edited": "Правка",
  "character.hidden": "Скрытие",
  "character.rejected": "Отказ",
  "character.deleted": "Удаление",
};

function History({ id }: { id: number }) {
  const [stack, set] = useState<number[]>([]);
  const d = useData<
    { id: number; action: string; reason: string; created_at: string }[]
  >(
    "admin/characters/" +
      id +
      "/history" +
      (stack.length ? "?before=" + stack.at(-1) : ""),
  );
  if (!d.value) return <Wait {...d} />;
  const rows = d.value;
  return (
    <>
      {!rows.length && <p>Решений нет</p>}
      {rows.map((x) => (
        <p key={x.id}>
          {new Date(x.created_at).toLocaleString("ru")} ·{" "}
          {actions[x.action] || x.action}: {x.reason}
        </p>
      ))}
      <Pages
        page={stack.length}
        more={rows.length === 50}
        change={(p) =>
          set(
            p < stack.length ? stack.slice(0, -1) : [...stack, rows.at(-1)!.id],
          )
        }
      />
    </>
  );
}

export function Editorial({ hero, reload }: Props) {
  const [busy, wait] = useState(false),
    [error, fail] = useState(""),
    [history, show] = useState(false);
  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget,
      fields = new FormData(form);
    const profile: Record<string, unknown> = { visibility: "public" };
    for (const key of Object.keys(t.fields)) {
      const value = fields.get(key);
      if (typeof value === "string")
        profile[key] = ["tags", "genres"].includes(key)
          ? value
              .split(",")
              .map((s) => s.trim())
              .filter(Boolean)
          : value;
    }
    wait(true);
    fail("");
    try {
      await api(
        "admin/characters" + (hero ? "/" + hero.id : ""),
        {
          profile,
          reason: fields.get("reason"),
          author_id: hero?.author_id ?? Number(fields.get("author_id")),
          version: hero?.version,
        },
        hero ? "PUT" : "POST",
      );
      form.reset();
      reload();
    } catch (e) {
      fail(errorText(e));
    } finally {
      wait(false);
    }
  }
  return (
    <section>
      {hero && (
        <>
          <h3>
            #{hero.id} · {hero.name} ·{" "}
            {(t.status as Record<string, string>)[hero.status]}
          </h3>
          <p>
            {hero.author} · Версия {hero.version} · Зрители: {hero.viewers} ·
            Запуски: {hero.launches} · Лайки: {hero.likes} · Оценка:{" "}
            {hero.rating ?? "нет"}
          </p>
          <details onToggle={(e) => show(e.currentTarget.open)}>
            <summary>Решения модерации</summary>
            {history && <History id={hero.id} />}
          </details>
        </>
      )}
      <details>
        <summary>
          {hero ? "Редактировать карточку" : "Создать персонажа"}
        </summary>
        <form onSubmit={submit} className="platform-settings">
          {!hero && (
            <label>
              Внутренний ID автора
              <input name="author_id" required type="number" min={1} />
            </label>
          )}
          {Object.entries(t.fields)
            .filter(([key]) => !["notes", "image_asset_id"].includes(key))
            .map(([key, label]) => {
              const value =
                hero?.profile[key] ?? (key === "language" ? "ru" : "");
              return (
                <label key={key}>
                  {label}
                  {["genres", "tags"].includes(key) ? " через запятую" : ""}
                  <textarea
                    name={key}
                    rows={2}
                    maxLength={
                      key === "name" ? 80 : key === "description" ? 350 : 3000
                    }
                    defaultValue={
                      Array.isArray(value) ? value.join(", ") : value
                    }
                    required={["name", "description", "opening"].includes(key)}
                  />
                </label>
              );
            })}
          <label>
            Причина
            <input required name="reason" minLength={3} maxLength={300} />
          </label>
          <button disabled={busy}>Сохранить на проверку</button>
        </form>
      </details>
      {hero && (
        <form
          className="actions"
          onSubmit={async (e) => {
            e.preventDefault();
            const data = new FormData(e.currentTarget);
            const status = (
              e.nativeEvent as SubmitEvent
            ).submitter?.getAttribute("value");
            if (
              !status ||
              (status === "deleted" &&
                !confirm(`Удалить персонажа «${hero.name}»?`))
            )
              return;
            wait(true);
            fail("");
            try {
              await api(
                "admin/characters/" + hero.id,
                {
                  version: hero.version,
                  status,
                  featured: data.has("featured"),
                  pinned: data.has("pinned"),
                  popular_badge: data.has("popular_badge"),
                  reason: data.get("reason"),
                },
                "PATCH",
              );
              reload();
            } catch (e) {
              fail(errorText(e));
            } finally {
              wait(false);
            }
          }}
        >
          <label className="agree">
            <input
              type="checkbox"
              name="featured"
              defaultChecked={hero.featured}
            />
            Выбор редакции
          </label>
          <label className="agree">
            <input
              type="checkbox"
              name="popular_badge"
              defaultChecked={hero.popular_badge}
            />
            Популярный
          </label>
          <label className="agree">
            <input type="checkbox" name="pinned" defaultChecked={hero.pinned} />
            Закрепить
          </label>
          <label>
            Причина решения
            <input name="reason" required minLength={3} maxLength={300} />
          </label>
          <button value="published" disabled={busy}>
            {hero.status === "published" ? "Сохранить отметки" : "Опубликовать"}
          </button>
          <button value="hidden" disabled={busy}>
            Скрыть
          </button>
          <button value="rejected" disabled={busy}>
            Отклонить
          </button>
          <button value="deleted" className="danger" disabled={busy}>
            Удалить
          </button>
        </form>
      )}
      {error && <p role="alert">{error}</p>}
    </section>
  );
}
