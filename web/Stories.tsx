import { useState } from "react";
import { ChevronLeft, Link2, Trash2, BookOpen } from "lucide-react";
import { api, errorText, telegram, useData, Wait } from "./shared";

type Line = { role: "intro" | "user" | "assistant"; content: string };
type Message = Line & { id: number };
type Story = {
  id: string;
  title: string;
  status: "review" | "published" | "hidden" | "rejected";
  excerpts: Line[];
};
const status = {
  review: "На проверке",
  published: "Опубликована",
  hidden: "Скрыта",
  rejected: "Отклонена",
};
const roles = { intro: "Пролог", user: "Игрок", assistant: "Персонаж" };

export function initialTarget() {
  const query = new URLSearchParams(location.search);
  const value = String(
    telegram?.initDataUnsafe?.start_param ||
      query.get("tgWebAppStartParam") ||
      query.get("open") ||
      "",
  );
  if (/^story_[a-f\d]{8}-(?:[a-f\d]{4}-){3}[a-f\d]{12}$/i.test(value))
    return { story: value.slice(6) };
  if (
    /^character_[1-9]\d{0,15}$/.test(value) &&
    Number.isSafeInteger(+value.slice(10))
  )
    return { hero: +value.slice(10) };
  return {};
}

export function Share({ bot, target }: { bot: string; target: string }) {
  const [notice, set] = useState("");
  const url = bot
    ? `https://t.me/${bot}?startapp=${target}`
    : `${location.origin}/?open=${target}`;
  return (
    <>
      <button
        type="button"
        onClick={async () => {
          try {
            await navigator.clipboard.writeText(url);
            set("Ссылка скопирована");
          } catch {
            set(url);
          }
        }}
      >
        <Link2 size={17} />
        Скопировать ссылку
      </button>
      {notice && (
        <small className="share-result" role="status">
          {notice}
        </small>
      )}
    </>
  );
}

function Excerpts({ lines }: { lines: Line[] }) {
  return (
    <div className="story-lines">
      {lines.map((line, index) => (
        <div key={index}>
          <b>{roles[line.role]}</b>
          <p>{line.content}</p>
        </div>
      ))}
    </div>
  );
}

export function StoryReader({
  id,
  close,
  show,
}: {
  id: string;
  close: () => void;
  show: (id: number) => void;
}) {
  const data = useData<{
    title: string;
    character: string;
    character_id: number;
    excerpts: Line[];
  }>("stories/" + id);
  const story = data.value;
  return (
    <section>
      <button onClick={close}>
        <ChevronLeft />
        Назад
      </button>
      {story ? (
        <>
          <h2>{story.title}</h2>
          <button onClick={() => show(story.character_id)}>
            {story.character}
          </button>
          <Excerpts lines={story.excerpts} />
        </>
      ) : (
        <Wait {...data} />
      )}
    </section>
  );
}

export function Publish({
  base,
  messages,
  more,
  previous,
  loading,
  close,
}: {
  base: string;
  messages: Message[];
  more: boolean;
  previous: () => void;
  loading: boolean;
  close: () => void;
}) {
  const [title, name] = useState(""),
    [ids, select] = useState<number[]>([]),
    [preview, review] = useState<Message[]>(),
    [confirmed, confirm] = useState(false),
    [pending, wait] = useState(false),
    [error, fail] = useState(""),
    [sent, finish] = useState(false);
  const selected = messages.filter((m) => ids.includes(m.id));
  const size = selected.reduce(
    (sum, m) => sum + Array.from(m.content).length,
    0,
  );
  async function send() {
    if (!preview || !confirmed || pending) return;
    wait(true);
    fail("");
    try {
      await api(base + "stories", {
        title: title.trim(),
        confirmed,
        excerpts: preview.map(({ id, content }) => ({ id, content })),
      });
      finish(true);
    } catch (e) {
      fail(errorText(e));
    } finally {
      wait(false);
    }
  }
  if (sent)
    return (
      <section>
        <p role="status">
          История отправлена на проверку. Статус доступен в профиле в разделе
          «Мои публикации».
        </p>
        <button onClick={close}>Вернуться в чат</button>
      </section>
    );
  return (
    <section className="story-editor">
      <button
        disabled={pending}
        onClick={() => {
          if (preview) {
            review(undefined);
            confirm(false);
            fail("");
          } else close();
        }}
      >
        <ChevronLeft />
        {preview ? "Изменить выбор" : "Отмена"}
      </button>
      {preview ? (
        <>
          <h3>Предпросмотр публикации</h3>
          <h2>{title.trim()}</h2>
          <Excerpts lines={preview} />
          <label className="agree">
            <input
              type="checkbox"
              checked={confirmed}
              disabled={pending}
              onChange={(e) => confirm(e.target.checked)}
            />
            Разрешаю опубликовать заголовок, ссылку на персонажа и эти реплики
            для всех пользователей 18+. Я проверил текст на личные данные.
          </label>
          <button
            className="primary"
            disabled={!confirmed || pending}
            onClick={send}
          >
            Отправить на проверку
          </button>
        </>
      ) : (
        <>
          <h3>Публикация отрывка</h3>
          <label>
            Заголовок
            <input
              maxLength={100}
              value={title}
              onChange={(e) => name(e.target.value)}
            />
          </label>
          {more && (
            <button onClick={previous} disabled={loading}>
              Загрузить предыдущие
            </button>
          )}
          <div className="story-lines">
            {messages.map((m) => (
              <label key={m.id}>
                <input
                  type="checkbox"
                  checked={ids.includes(m.id)}
                  disabled={!ids.includes(m.id) && ids.length >= 20}
                  onChange={(e) =>
                    select(
                      e.target.checked
                        ? [...ids, m.id]
                        : ids.filter((id) => id !== m.id),
                    )
                  }
                />
                <span>
                  <b>{roles[m.role]}</b>
                  <p>{m.content}</p>
                </span>
              </label>
            ))}
          </div>
          <small>
            Выбрано: {selected.length} из 20 · {size} из 24 000 символов
          </small>
          <button
            className="primary"
            disabled={
              !title.trim() ||
              !selected.length ||
              size > 24000 ||
              ids.length !== selected.length
            }
            onClick={() => review(selected)}
          >
            Предпросмотр
          </button>
        </>
      )}
      {error && <p role="alert">{error}</p>}
    </section>
  );
}

export function Pages({
  page,
  change,
  more,
}: {
  page: number;
  change: (p: number) => void;
  more: boolean;
}) {
  return page || more ? (
    <div className="actions">
      <button disabled={!page} onClick={() => change(page - 1)}>
        Назад
      </button>
      <span>{page + 1}</span>
      <button disabled={!more} onClick={() => change(page + 1)}>
        Далее
      </button>
    </div>
  ) : null;
}

export function StoryList({
  viewer,
}: {
  viewer?: { bot: string; read: (id: string) => void };
}) {
  const [page, change] = useState(0),
    [error, fail] = useState(""),
    [pending, wait] = useState(false);
  const path = viewer ? "stories" : "admin/stories";
  const data = useData<Story[]>(path + "?offset=" + page * 50);
  async function act(id: string, decision?: string) {
    const reason = decision ? prompt("Причина решения")?.trim() : undefined;
    if (decision && !reason) return;
    if (
      !decision &&
      !confirm("Удалить публикацию и отключить ссылку? Чат сохранится.")
    )
      return;
    fail("");
    wait(true);
    try {
      await api(
        path + "/" + id,
        decision ? { status: decision, reason } : undefined,
        decision ? "PATCH" : "DELETE",
      );
      if (page && data.value?.length === 1 && decision !== "published")
        change(page - 1);
      else data.reload();
    } catch (e) {
      fail(errorText(e));
    } finally {
      wait(false);
    }
  }
  if (!data.value) return <Wait {...data} />;
  return (
    <section>
      {error && <p role="alert">{error}</p>}
      {!data.value.length && <p>Нет публикаций</p>}
      {data.value.map((s) => (
        <div key={s.id} className="story-entry">
          <h3>{s.title}</h3>
          <small>{status[s.status]}</small>
          {viewer ? (
            <div className="actions">
              {s.status === "published" && (
                <>
                  <button onClick={() => viewer.read(s.id)}>
                    <BookOpen size={17} />
                    Читать
                  </button>
                  <Share bot={viewer.bot} target={"story_" + s.id} />
                </>
              )}
              <button
                className="danger"
                disabled={pending}
                onClick={() => act(s.id)}
              >
                <Trash2 size={17} />
                Отозвать
              </button>
            </div>
          ) : (
            <>
              <Excerpts lines={s.excerpts} />
              <div className="actions">
                {s.status === "review" ? (
                  <>
                    <button
                      disabled={pending}
                      onClick={() => act(s.id, "published")}
                    >
                      Опубликовать
                    </button>
                    <button
                      disabled={pending}
                      onClick={() => act(s.id, "rejected")}
                    >
                      Отклонить
                    </button>
                  </>
                ) : (
                  <button
                    disabled={pending}
                    onClick={() => act(s.id, "hidden")}
                  >
                    Скрыть
                  </button>
                )}
              </div>
            </>
          )}
        </div>
      ))}
      <Pages page={page} change={change} more={data.value.length === 50} />
    </section>
  );
}
