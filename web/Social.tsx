import { useState } from "react";
import {
  Bell,
  Check,
  ChevronRight,
  Flag,
  Users,
  BookOpen,
  Trophy,
} from "lucide-react";
import { api, errorText, useData, Wait } from "./shared";
import { Pages, StoryList } from "./Stories";

function Authors({
  following,
  show,
}: {
  following: boolean;
  show: (id: number) => void;
}) {
  const [page, change] = useState(0);
  const data = useData<
    {
      id: number;
      name: string;
      followers: number;
      characters: number;
      launches: number;
    }[]
  >(`community/authors?following=${following}&offset=${page * 50}`);
  if (!data.value) return <Wait {...data} />;
  return (
    <div className="list">
      {!data.value.length && (
        <p>{following ? "Пока нет подписок" : "Нет авторов"}</p>
      )}
      {data.value.map((a, i) => (
        <button key={a.id} onClick={() => show(a.id)}>
          <span>
            {!following && `${page * 50 + i + 1}. `}
            {a.name}
            <br />
            <small>
              Подписчики: {a.followers} · Персонажи: {a.characters} · Запуски:{" "}
              {a.launches}
            </small>
          </span>
          <ChevronRight />
        </button>
      ))}
      <Pages page={page} change={change} more={data.value.length === 50} />
    </div>
  );
}

function Inbox() {
  const [stack, set] = useState<number[]>([]),
    [error, fail] = useState("");
  const data = useData<
    { id: number; content: string; status: string; created_at: string }[]
  >("notifications" + (stack.length ? "?before=" + stack.at(-1) : ""));
  if (!data.value) return <Wait {...data} />;
  const rows = data.value;
  return (
    <>
      {error && <p role="alert">{error}</p>}
      {!rows.length && <p>Нет уведомлений</p>}
      {rows.map((n) => (
        <article key={n.id}>
          <div>
            <time>{new Date(n.created_at).toLocaleString("ru")}</time>
            <p>{n.content}</p>
          </div>
          {n.status === "new" && (
            <button
              title="Отметить прочитанным"
              aria-label="Отметить прочитанным"
              onClick={async () => {
                try {
                  await api("notifications/" + n.id, undefined, "PATCH");
                  fail("");
                  data.reload();
                } catch (e) {
                  fail(errorText(e));
                }
              }}
            >
              <Check size={18} />
            </button>
          )}
        </article>
      ))}
      <Pages
        page={stack.length}
        more={rows.length === 50}
        change={(n) =>
          set(
            n < stack.length ? stack.slice(0, -1) : [...stack, rows.at(-1)!.id],
          )
        }
      />
    </>
  );
}

export function Social({
  show,
  bot,
  read,
}: {
  show: (id: number) => void;
  bot: string;
  read: (id: string) => void;
}) {
  const [tab, go] = useState(-1);
  const labels = [
    "Рейтинг авторов",
    "Подписки",
    "Уведомления",
    "Мои публикации",
  ];
  return (
    <section>
      <div className="actions">
        {[Trophy, Users, Bell, BookOpen].map((Icon, i) => (
          <button
            key={i}
            aria-pressed={tab === i}
            onClick={() => go(tab === i ? -1 : i)}
          >
            <Icon size={17} />
            {labels[i]}
          </button>
        ))}
      </div>
      {tab >= 0 && <h3>{labels[tab]}</h3>}
      {(tab === 0 || tab === 1) && (
        <Authors key={tab} following={tab === 1} show={show} />
      )}
      {tab === 2 && <Inbox />}
      {tab === 3 && <StoryList viewer={{ bot, read }} />}
    </section>
  );
}

export function Report({ target }: { target: string }) {
  const [message, set] = useState(""),
    [pending, wait] = useState(false);
  return (
    <details>
      <summary>
        <Flag size={15} /> Пожаловаться
        {target.startsWith("comments") ? " на комментарий" : " на персонажа"}
      </summary>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          const form = e.currentTarget;
          wait(true);
          try {
            await api(
              target + "/report",
              Object.fromEntries(new FormData(form)),
            );
            set("Жалоба направлена на проверку.");
            form.reset();
          } catch (err) {
            set(errorText(err));
          } finally {
            wait(false);
          }
        }}
      >
        <label>
          Категория
          <select name="category" required defaultValue="">
            <option value="">Выберите</option>
            <option value="safety">Безопасность</option>
            <option value="spam">Спам</option>
            <option value="copyright">Авторские права</option>
            <option value="harassment">Травля</option>
            <option value="other">Другое</option>
          </select>
        </label>
        <label>
          Причина
          <textarea required name="reason" minLength={8} maxLength={800} />
        </label>
        <button disabled={pending}>Отправить жалобу</button>
        {message && <p role="status">{message}</p>}
      </form>
    </details>
  );
}
