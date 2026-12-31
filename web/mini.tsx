import { createRoot } from "react-dom/client";
import { Report, Social } from "./Social";
import { initialTarget, Publish, Share, StoryReader } from "./Stories";
import { useState, useEffect, useRef } from "react";
import {
  House,
  Compass,
  MessagesSquare,
  UserRound,
  ArrowRight,
  Send,
  Coins,
  Plus,
  ChevronLeft,
  Heart,
  ThumbsUp,
  Search,
  BookOpen,
  ShieldCheck,
  Repeat2,
  Square,
  Feather,
  Trash2,
  Settings2,
  Pin,
  Archive,
  Pencil,
  GitBranch,
  Download,
} from "lucide-react";
import {
  Config,
  GenerationPolicy,
  Scale,
  Hero,
  Person,
  ApiError,
  api,
  session,
  Shell,
  t,
  telegram,
  useData,
  Wait,
  errorText,
  AssetImage,
  uploadMedia,
} from "./shared";

import { VoiceInput, VoiceSettings, Speech, MediaConfig } from "./voice";

function Legal({ c }: { c: Config }) {
  return (
    <footer>
      {[
        [c.terms, t.legal],
        [c.privacy, t.privacy],
        [c.support, t.support],
      ].map(
        ([url, label]) =>
          url && (
            <a href={url} key={url} target="_blank" rel="noreferrer">
              {label}
            </a>
          ),
      )}
    </footer>
  );
}
function App() {
  const d = useData<Config>("config"),
    c = d.value;
  const [stage, set] = useState("guest"),
    [err, fail] = useState(""),
    [agree, check] = useState(false);
  async function login() {
    if (!telegram?.initData) return;
    set("busy");
    fail("");
    try {
      const r = await api("auth/telegram", { initData: telegram.initData });
      session(r.token);
      set(r.adult ? "in" : "age");
    } catch (e) {
      fail(errorText(e));
      set("guest");
    }
  }
  useEffect(() => {
    telegram?.ready();
    telegram?.expand();
    login();
    const expire = () => {
      set("guest");
      check(false);
      fail(t.errors.invalid_telegram);
    };
    window.addEventListener("expired", expire);
    return () => window.removeEventListener("expired", expire);
  }, []);
  if (!c) return <Wait {...d} />;
  async function confirmAge() {
    try {
      await api("users/me/consent", {
        accepted: agree,
        version: c!.age_version,
      });
      set("in");
    } catch (e) {
      fail(errorText(e));
    }
  }
  return (
    <Shell config={c} signed={stage === "in"}>
      {stage === "in" ? (
        <Main c={c} />
      ) : (
        <main className="welcome">
          <div className="landscape">
            <img src="/valley.webp" alt="" />
            <span>18+</span>
          </div>
          <div className="copy">
            <h1>{t.welcome}</h1>
            <p>{t.subtitle}</p>
            {stage === "age" ? (
              <>
                <label className="agree">
                  <input
                    type="checkbox"
                    checked={agree}
                    onChange={(e) => check(e.target.checked)}
                  />
                  {c.age_text}
                </label>
                <button
                  className="primary"
                  disabled={!agree}
                  onClick={confirmAge}
                >
                  {t.confirm}
                  <ArrowRight size={19} />
                </button>
              </>
            ) : stage === "busy" ? (
              <Wait err="" reload={login} />
            ) : (
              <>
                {telegram?.initData ? (
                  <button className="primary" onClick={login}>
                    <Send size={18} />
                    {t.retry}
                  </button>
                ) : c.bot ? (
                  <a
                    className="primary"
                    href={
                      "https://t.me/" +
                      c.bot +
                      "?startapp" +
                      (initialTarget().story
                        ? "=story_" + initialTarget().story
                        : initialTarget().hero
                          ? "=character_" + initialTarget().hero
                          : "")
                    }
                  >
                    <Send size={18} />
                    {t.open}
                  </a>
                ) : (
                  <div className="rule">
                    <ShieldCheck size={19} />
                    {t.warning}
                  </div>
                )}
                <p className="status">
                  {c.local && !c.configured
                    ? t.local
                    : !telegram?.initData
                      ? t.outside
                      : ""}
                </p>
              </>
            )}
            {err && <p role="alert">{err}</p>}
            <Legal c={c} />
          </div>
        </main>
      )}
    </Shell>
  );
}

type Branch = {
  id: number;
  title: string;
  model: string;
  chat_id: number;
  character_id: number;
  model_id?: number;
  archived?: boolean;
  pinned?: boolean;
  character?: string;
  settings?: Record<string, any>;
};
function Main({ c }: { c: Config }) {
  const [tab, go] = useState(0),
    [hero, show] = useState<number | undefined>(() => initialTarget().hero),
    [story, read] = useState<string | undefined>(() => initialTarget().story),
    [edit, form] = useState<Record<string, any>>(),
    [branch, open] = useState<Branch>(),
    [authorId, showAuthor] = useState<number>(),
    [view, filter] = useState("public"),
    [wallet, pay] = useState(false),
    [shortfall, topUp] = useState(false),
    [available, setAvailable] = useState<number>(),
    [profileError, fail] = useState("");
  useEffect(() => {
    const listener = (event: Event) => {
      open((event as CustomEvent<Branch>).detail);
      go(2);
      show(undefined);
      form(undefined);
    };
    window.addEventListener("open-branch", listener);
    return () => window.removeEventListener("open-branch", listener);
  }, []);
  const media = useData<MediaConfig>("media/config");
  const p = useData<Person>("users/me"),
    user = p.value;
  function reset(i: number) {
    go(i);
    read(undefined);
    show(undefined);
    form(undefined);
    showAuthor(undefined);
    open(undefined);
    filter("public");
    pay(false);
    topUp(false);
    setAvailable(undefined);
    p.reload();
  }
  if (!user) return <Wait {...p} />;
  return (
    <main className="main">
      <div className="row">
        <h2>{branch?.title || t.nav[tab]}</h2>
        <button
          className="balance"
          onClick={() => {
            if (wallet) {
              setAvailable(undefined);
              p.reload();
            }
            pay(!wallet);
          }}
        >
          <Coins size={18} />
          {available ?? user.balance - user.reserved}
          <Plus size={17} />
        </button>
      </div>
      {wallet && branch && (
        <dialog
          className="top-up"
          aria-labelledby="wallet-title"
          ref={(node) => {
            if (node && !node.open) node.showModal();
          }}
          onClose={() => {
            pay(false);
            topUp(false);
          }}
        >
          <form method="dialog">
            <button>
              <ChevronLeft size={17} />
              {t.backToChat}
            </button>
          </form>
          <h2 id="wallet-title">{t.topUp}</h2>
          {shortfall && <p role="alert">{t.errors.insufficient}</p>}
          <Wallet c={c} sync={setAvailable} compact />
        </dialog>
      )}
      {wallet && !branch ? (
        <Wallet c={c} sync={setAvailable} />
      ) : edit ? (
        <Editor
          value={edit}
          canBuild={c.character_builder}
          close={() => {
            form(undefined);
            show(undefined);
            go(3);
          }}
        />
      ) : hero ? (
        <Detail
          id={hero}
          bot={c.bot}
          user={user}
          showAuthor={(id) => {
            show(undefined);
            showAuthor(id);
          }}
          form={form}
          back={() => show(undefined)}
          start={(b) => {
            show(undefined);
            read(undefined);
            showAuthor(undefined);
            go(2);
            open(b);
          }}
        />
      ) : story ? (
        <StoryReader id={story} close={() => read(undefined)} show={show} />
      ) : authorId ? (
        <AuthorPage
          id={authorId}
          self={user.id === authorId}
          back={() => showAuthor(undefined)}
          show={show}
        />
      ) : branch ? (
        <Chat
          key={branch.id}
          b={branch}
          topUp={() => {
            topUp(true);
            pay(true);
          }}
          sync={setAvailable}
          policy={c.generation_policy}
          user={user}
          media={media.value}
          show={show}
          changed={open}
          close={() => reset(2)}
        />
      ) : tab === 2 ? (
        <Branches open={open} />
      ) : tab === 3 ? (
        <>
          {user.avatar && (
            <img
              className="profile-avatar"
              src={user.avatar}
              alt=""
              referrerPolicy="no-referrer"
            />
          )}
          <h3>{user.name}</h3>
          <small>Telegram ID: {user.telegram_id}</small>
          <Social show={showAuthor} bot={c.bot} read={read} />
          <GenerationDefaults user={user} policy={c.generation_policy} />
          {media.value ? (
            <VoiceSettings config={media.value} user={user} reload={p.reload} />
          ) : (
            <Wait {...media} />
          )}
          {profileError && (
            <p className="notice" role="alert">
              {profileError}
            </p>
          )}
          <div className="actions">
            <button onClick={() => form({})}>
              <Plus />
              {t.create}
            </button>
            <button
              onClick={() => {
                go(1);
                filter("mine");
              }}
            >
              {t.mine}
            </button>
            <button
              onClick={() => {
                go(1);
                filter("favorites");
              }}
            >
              {t.favorite}
            </button>
            <button onClick={() => pay(true)}>{t.wallet}</button>
            <button
              onClick={async () => {
                try {
                  const data = await api("users/me/export");
                  const url = URL.createObjectURL(
                    new Blob([JSON.stringify(data, null, 2)], {
                      type: "application/json",
                    }),
                  );
                  const link = document.createElement("a");
                  link.href = url;
                  link.download = "roleplay-account-export.json";
                  link.click();
                  URL.revokeObjectURL(url);
                } catch (e) {
                  fail(errorText(e));
                }
              }}
            >
              <Download size={18} />
              Выгрузить мои данные
            </button>
            <button
              className="danger"
              onClick={async () => {
                if (
                  !window.confirm(
                    "Удалить аккаунт и его персональные данные? Это действие нельзя отменить.",
                  )
                )
                  return;
                try {
                  await api("users/me", undefined, "DELETE");
                  session("");
                  location.reload();
                } catch (e) {
                  fail(errorText(e));
                }
              }}
            >
              <Trash2 size={18} />
              Удалить аккаунт
            </button>
            <button
              onClick={async () => {
                await api("auth/logout", {});
                session("");
                location.reload();
              }}
            >
              {t.logout}
            </button>
          </div>
          <Legal c={c} />
        </>
      ) : (
        <>
          {tab === 0 ? (
            <>
              <h3>Здравствуйте, {user.name}</h3>
              <button className="search" onClick={() => go(1)}>
                <Search size={18} />
                {t.search}
              </button>
              <Branches open={open} first />
              <Catalog home show={show} view="public" />
            </>
          ) : (
            <Catalog show={show} view={view} />
          )}
        </>
      )}
      <nav>
        {[House, Compass, MessagesSquare, UserRound].map((Icon, i) => (
          <button key={i} aria-current={tab === i} onClick={() => reset(i)}>
            <Icon size={22} />
            {t.nav[i]}
          </button>
        ))}
      </nav>
    </main>
  );
}
function Catalog({
  show,
  home = false,
  view,
  authorFilter,
}: {
  show: (i: number) => void;
  home?: boolean;
  view: string;
  authorFilter?: number;
}) {
  const [query, set] = useState(""),
    [sort, order] = useState("popular"),
    [genre, tag] = useState(""),
    [offset, page] = useState(0),
    [gender, setGender] = useState(""),
    [species, setSpecies] = useState(""),
    [language, setLanguage] = useState(""),
    [personality, setPersonality] = useState(""),
    [relation, setRelation] = useState(""),
    [author, setAuthor] = useState(authorFilter ? String(authorFilter) : ""),
    [after, setAfter] = useState(""),
    [before, setBefore] = useState(""),
    [catalogView, setCatalogView] = useState(view),
    [homeSort, setHomeSort] = useState("popular");
  useEffect(() => setCatalogView(view), [view]);
  useEffect(() => {
    setAuthor(authorFilter ? String(authorFilter) : "");
  }, [authorFilter]);
  const params = new URLSearchParams({
    q: query,
    sort: home ? homeSort : sort,
    genre,
    gender,
    species,
    language,
    personality,
    relation,
    view: home
      ? homeSort === "recommended"
        ? "recommended"
        : homeSort === "featured"
          ? "featured"
          : "public"
      : catalogView,
    offset: String(offset),
  });
  if (author) params.set("author", author);
  if (after) params.set("published_after", new Date(after).toISOString());
  if (before)
    params.set(
      "published_before",
      new Date(before + "T23:59:59").toISOString(),
    );
  const d = useData<Hero[]>("catalog/characters?" + params);
  return (
    <>
      {home ? (
        <>
          <h3>
            {homeSort === "recommended"
              ? "Для вас"
              : homeSort === "featured"
                ? "Подборки"
                : t.sort[homeSort as keyof typeof t.sort]}
          </h3>
          <div className="actions">
            {(
              ["popular", "new", "growing", "recommended", "featured"] as const
            ).map((key) => (
              <button
                key={key}
                aria-pressed={homeSort === key}
                onClick={() => {
                  setHomeSort(key);
                  page(0);
                }}
              >
                {key === "recommended"
                  ? "Для вас"
                  : key === "featured"
                    ? "Подборки"
                    : t.sort[key]}
              </button>
            ))}
          </div>
          {homeSort === "featured" && <Collections show={show} />}
        </>
      ) : (
        <>
          <div className="actions">
            {[
              ["public", "Каталог"],
              ["favorites", "Избранное"],
              ["recent", "Недавние"],
              ["featured", "Подборки"],
              ["following", "Авторы"],
              ["mine", "Мои"],
            ].map(([key, label]) => (
              <button
                key={key}
                aria-pressed={catalogView === key}
                onClick={() => {
                  setCatalogView(key);
                  page(0);
                }}
              >
                {label}
              </button>
            ))}
          </div>
          <div className="filters">
            <input
              placeholder={t.search}
              value={query}
              onChange={(e) => {
                set(e.target.value);
                page(0);
              }}
            />
            <select
              aria-label="Гендер"
              value={gender}
              onChange={(e) => {
                setGender(e.target.value);
                page(0);
              }}
            >
              <option value="">Любой гендер</option>
              {[
                ["M", "Мужской"],
                ["F", "Женский"],
                ["other", "Другой"],
                ["unspecified", "Не указан"],
              ].map(([v, l]) => (
                <option key={v} value={v}>
                  {l}
                </option>
              ))}
            </select>
            <input
              aria-label="Тип персонажа"
              placeholder={t.fields.species}
              value={species}
              onChange={(e) => {
                setSpecies(e.target.value);
                page(0);
              }}
            />
            <input
              aria-label="Язык"
              placeholder={t.fields.language}
              value={language}
              onChange={(e) => {
                setLanguage(e.target.value);
                page(0);
              }}
            />
            <input
              aria-label="Характер"
              placeholder="Черта характера"
              value={personality}
              onChange={(e) => {
                setPersonality(e.target.value);
                page(0);
              }}
            />
            <input
              aria-label="Отношение к пользователю"
              placeholder={t.fields.relation}
              value={relation}
              onChange={(e) => {
                setRelation(e.target.value);
                page(0);
              }}
            />
            <input
              aria-label="Автор"
              inputMode="numeric"
              placeholder="ID автора"
              value={author}
              onChange={(e) => {
                setAuthor(e.target.value.replace(/\D/g, ""));
                page(0);
              }}
            />
            <label>
              С{" "}
              <input
                type="date"
                value={after}
                onChange={(e) => {
                  setAfter(e.target.value);
                  page(0);
                }}
              />
            </label>
            <label>
              По{" "}
              <input
                type="date"
                value={before}
                onChange={(e) => {
                  setBefore(e.target.value);
                  page(0);
                }}
              />
            </label>
            <input
              placeholder={t.fields.genres}
              value={genre}
              onChange={(e) => {
                tag(e.target.value);
                page(0);
              }}
            />
            <select
              value={sort}
              onChange={(e) => {
                order(e.target.value);
                page(0);
              }}
            >
              {Object.entries(t.sort).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
          </div>
        </>
      )}
      {!d.value ? (
        <Wait {...d} />
      ) : !d.value.length ? (
        <p className="empty">{t.empty}</p>
      ) : (
        <div className="list">
          {d.value.map((h) => (
            <button key={h.id} onClick={() => show(h.id)}>
              {h.profile.image_asset_id ? (
                <AssetImage id={h.profile.image_asset_id} />
              ) : (
                <BookOpen />
              )}
              <div>
                <strong>{h.name}</strong>
                <Badges hero={h} />
                <p>{h.description}</p>
                <small>
                  {h.author} · {h.profile.genres?.join(", ")} ·{" "}
                  {h.profile.language} · {h.launches}{" "}
                  {h.rating ? "★ " + h.rating : ""}
                </small>
              </div>
            </button>
          ))}
        </div>
      )}
      {offset > 0 && <button onClick={() => page(offset - 24)}>Назад</button>}
      {d.value?.length === 24 && (
        <button onClick={() => page(offset + 24)}>Далее</button>
      )}
    </>
  );
}
function Badges({ hero }: { hero: Hero }) {
  const labels = [
    hero.featured && "Выбор редакции",
    hero.popular_badge && "Популярный",
  ].filter(Boolean);
  return labels.length ? (
    <small className="badges">{labels.join(" · ")}</small>
  ) : null;
}
function Editor({
  value,
  close,
  canBuild,
}: {
  value: Record<string, any>;
  close: () => void;
  canBuild: boolean;
}) {
  const [draft, update] = useState<Record<string, any>>(
      value.profile || { language: "ru" },
    ),
    [preview, toggle] = useState(false),
    [err, fail] = useState(""),
    [idea, setIdea] = useState(""),
    [imagePrompt, setImagePrompt] = useState(""),
    [imageStatus, setImageStatus] = useState(""),
    media = useData<{ image_generation: boolean }>("media/config");
  async function portrait(file?: File) {
    setImageStatus(file ? "Загружаем портрет…" : "ИИ создаёт портрет…");
    fail("");
    try {
      const asset = file
        ? await uploadMedia("media/images/upload", file, file.name)
        : await api("media/images/generate", { prompt: imagePrompt });
      update((prev) => ({ ...prev, image_asset_id: asset.id }));
    } catch (e) {
      fail(errorText(e));
    } finally {
      setImageStatus("");
    }
  }
  async function buildDraft() {
    try {
      update(await api("characters/draft", { idea }));
      fail("");
    } catch (e) {
      fail(errorText(e));
    }
  }
  async function save() {
    try {
      await api(
        "characters" + (value.id ? "/" + value.id : ""),
        draft,
        value.id ? "PUT" : "POST",
      );
      close();
    } catch (e) {
      fail(errorText(e));
    }
  }
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (!imageStatus) toggle(true);
      }}
    >
      <button type="button" onClick={close}>
        <ChevronLeft />
        Назад
      </button>
      {preview ? (
        <>
          <h3>{draft.name}</h3>
          <AssetImage id={draft.image_asset_id} />
          <p>{draft.description}</p>
          <blockquote>{draft.opening}</blockquote>
          <button type="button" onClick={() => toggle(false)}>
            Изменить
          </button>
          <button type="button" className="primary" onClick={save}>
            {draft.visibility === "public" ? "На проверку" : "Сохранить"}
          </button>
        </>
      ) : (
        <>
          {canBuild && (
            <label>
              Идея персонажа
              <textarea
                value={idea}
                maxLength={4000}
                onChange={(e) => setIdea(e.target.value)}
              />
              <button
                type="button"
                disabled={idea.trim().length < 12}
                onClick={buildDraft}
              >
                Создать черновик с ИИ
              </button>
            </label>
          )}
          <section>
            <h3>Изображение персонажа</h3>
            <AssetImage id={draft.image_asset_id} />
            {imageStatus && <p role="status">{imageStatus}</p>}
            {draft.image_asset_id && (
              <button
                disabled={!!imageStatus}
                type="button"
                onClick={() => update({ ...draft, image_asset_id: null })}
              >
                Убрать портрет
              </button>
            )}
            <label>
              Загрузить изображение
              <input
                type="file"
                disabled={!!imageStatus}
                accept="image/png,image/jpeg,image/webp"
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  e.target.value = "";
                  if (file) void portrait(file);
                }}
              />
            </label>
            {media.value?.image_generation && (
              <>
                <label>
                  Описание портрета
                  <textarea
                    value={imagePrompt}
                    maxLength={2000}
                    onChange={(e) => setImagePrompt(e.target.value)}
                  />
                </label>
                <button
                  type="button"
                  disabled={!!imageStatus || imagePrompt.trim().length < 3}
                  onClick={() => portrait()}
                >
                  Создать изображение с ИИ
                </button>
              </>
            )}
          </section>
          {Object.entries(t.fields)
            .filter(([k]) => k !== "image_asset_id")
            .map(([k, label]) => (
              <label key={k}>
                {label}
                <textarea
                  required={["name", "description", "opening"].includes(k)}
                  defaultValue={
                    Array.isArray(draft[k]) ? draft[k].join(", ") : draft[k]
                  }
                  rows={
                    [
                      "name",
                      "language",
                      "species",
                      "gender",
                      "genres",
                      "tags",
                    ].includes(k)
                      ? 1
                      : 3
                  }
                  onChange={(e) =>
                    update({
                      ...draft,
                      [k]: ["genres", "tags"].includes(k)
                        ? e.target.value
                            .split(",")
                            .map((x) => x.trim())
                            .filter(Boolean)
                        : e.target.value,
                    })
                  }
                />
              </label>
            ))}
          <label className="agree">
            <input
              type="checkbox"
              checked={draft.visibility === "public"}
              onChange={(e) =>
                update({
                  ...draft,
                  visibility: e.target.checked ? "public" : "private",
                })
              }
            />
            Запросить публикацию
          </label>
          <button disabled={!!imageStatus} className="primary">
            Предпросмотр
          </button>
        </>
      )}
      {err && <p role="alert">{err}</p>}
    </form>
  );
}
function Detail({
  bot,
  id,
  user,
  form,
  back,
  start,
  showAuthor,
}: {
  id: number;
  user: Person;
  form: (v: Hero) => void;
  back: () => void;
  start: (b: Branch) => void;
  showAuthor: (id: number) => void;
  bot: string;
}) {
  const d = useData<Hero>("characters/" + id),
    h = d.value,
    m = useData<
      {
        id: number;
        name: string;
        description: string;
        capabilities: {
          provider?: string;
          speed?: string;
          streaming?: boolean;
        };
        limits: { output?: number };
      }[]
    >("models"),
    [err, fail] = useState(""),
    comments = useData<any[]>("characters/" + id + "/comments");
  if (!h)
    return (
      <>
        <button onClick={back}>
          <ChevronLeft />
          Назад
        </button>
        <Wait {...d} />
      </>
    );
  return (
    <section>
      <button onClick={back}>
        <ChevronLeft />
        Назад
      </button>
      <h2>{h.name}</h2>
      <Badges hero={h} />
      <small>
        Запуски: {h.launches} · Оценка: {h.rating ?? "нет"} · Отзывы:{" "}
        {h.comments_count}
        {h.author_id === user.id && ` · Зрители: ${h.viewers}`}
      </small>
      <AssetImage id={h.profile.image_asset_id} />
      <p>
        {(t.status as any)[h.status]} · {h.author}
      </p>
      {h.author_id !== user.id && (
        <button onClick={() => showAuthor(h.author_id)}>
          Автор: {h.author}
        </button>
      )}
      {Object.entries(t.fields)
        .slice(1)
        .map(([k, label]) =>
          h.profile[k]?.length ? (
            <div key={k}>
              <h3>{label}</h3>
              <p>{String(h.profile[k])}</p>
            </div>
          ) : null,
        )}
      <div className="actions">
        {h.status === "published" && (
          <>
            <button
              aria-pressed={h.liked}
              onClick={async () => {
                try {
                  await api("characters/" + id + "/reaction", {
                    liked: !h.liked,
                  });
                  d.reload();
                } catch (e) {
                  fail(errorText(e));
                }
              }}
            >
              <ThumbsUp size={18} />
              Нравится · {h.likes}
            </button>
            {h.visibility === "public" && (
              <Share bot={bot} target={"character_" + id} />
            )}
            <button
              aria-pressed={h.favorite}
              onClick={async () => {
                try {
                  await api("characters/" + id + "/reaction", {
                    favorite: !h.favorite,
                  });
                  d.reload();
                } catch (e) {
                  fail(errorText(e));
                }
              }}
            >
              <Heart fill={h.favorite ? "currentColor" : "none"} />
              {t.favorite}
            </button>
          </>
        )}
        {h.status === "published" && <Rating id={id} refresh={d.reload} />}
        {h.author_id === user.id && (
          <>
            <button onClick={() => form(h)}>Изменить</button>
            <button
              onClick={async () => {
                if (confirm("Удалить персонажа?")) {
                  await api("characters/" + id, undefined, "DELETE");
                  back();
                }
              }}
            >
              <Trash2 />
              Удалить
            </button>
          </>
        )}
      </div>
      <h3>Начать историю</h3>
      {!m.value ? (
        <Wait {...m} />
      ) : !m.value.length ? (
        <p>Нет доступных моделей</p>
      ) : (
        m.value.map((x) => (
          <button
            key={x.id}
            onClick={async () => {
              try {
                start(await api("chats", { character_id: id, model_id: x.id }));
              } catch (e) {
                fail(errorText(e));
              }
            }}
          >
            <span>
              {x.name}
              <br />
              <small>
                {[
                  x.description,
                  x.capabilities.provider,
                  x.capabilities.speed,
                  x.capabilities.streaming ? "Потоковая выдача" : "",
                  x.limits.output
                    ? "До " + x.limits.output + " токенов ответа"
                    : "",
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </small>
            </span>
            <ArrowRight />
          </button>
        ))
      )}
      {err && <p role="alert">{err}</p>}
      {h.status === "published" && (
        <Community
          id={id}
          comments={comments.value || []}
          reload={comments.reload}
        />
      )}
    </section>
  );
}
function bounded(scale: Scale, value?: number) {
  return Math.max(
    scale.minimum,
    Math.min(scale.maximum, value ?? scale.default),
  );
}
function GenerationDefaults({
  user,
  policy,
}: {
  user: Person;
  policy: GenerationPolicy;
}) {
  const [message, setMessage] = useState(""),
    [busy, setBusy] = useState(false);
  const defaults = user.settings.generation || {};
  return (
    <details>
      <summary>Настройки новых сюжетов</summary>
      <form
        onChange={() => setMessage("")}
        onSubmit={async (e) => {
          e.preventDefault();
          const generation = Object.fromEntries(new FormData(e.currentTarget));
          setBusy(true);
          try {
            await api("users/me", { generation }, "PATCH");
            setMessage("Настройки сохранены. Открытые ветки не изменены.");
          } catch (err) {
            setMessage(errorText(err));
          } finally {
            setBusy(false);
          }
        }}
      >
        <label>
          Длина ответа
          <select
            name="response_length"
            defaultValue={defaults.response_length ?? policy.response_length}
          >
            <option value="short">Короткий</option>
            <option value="normal">Обычный</option>
            <option value="long">Развёрнутый</option>
          </select>
        </label>
        <label>
          Стиль
          <input
            name="style"
            maxLength={180}
            defaultValue={defaults.style ?? policy.style}
          />
        </label>
        <label>
          Темп
          <input
            name="pace"
            maxLength={100}
            defaultValue={defaults.pace ?? policy.pace}
          />
        </label>
        <label>
          Подробность
          <input
            name="detail"
            type="range"
            min={policy.detail.minimum}
            max={policy.detail.maximum}
            defaultValue={bounded(policy.detail, defaults.detail)}
          />
        </label>
        <label>
          Инициатива персонажа
          <input
            name="initiative"
            type="range"
            min={policy.initiative.minimum}
            max={policy.initiative.maximum}
            defaultValue={bounded(policy.initiative, defaults.initiative)}
          />
        </label>
        <button disabled={busy}>Сохранить для новых веток</button>
        <p role="status">{message}</p>
      </form>
    </details>
  );
}
function Branches({
  open,
  first = false,
}: {
  open: (b: Branch) => void;
  first?: boolean;
}) {
  const [archived, setArchive] = useState(false),
    [offset, setOffset] = useState(0);
  const size = 20;
  const d = useData<Branch[]>(
    first
      ? "chats?recent=true&archived=false&limit=1"
      : `chats?archived=${archived}&offset=${offset}&limit=${size + 1}`,
  );
  return (
    <>
      {!first && (
        <div className="actions">
          {[false, true].map((a) => (
            <button
              key={String(a)}
              aria-pressed={a === archived}
              className={a === archived ? "primary" : ""}
              onClick={() => {
                setOffset(0);
                setArchive(a);
              }}
            >
              {a ? "Архив" : "Активные"}
            </button>
          ))}
        </div>
      )}
      {!d.value ? (
        <Wait {...d} />
      ) : !d.value.length ? (
        first ? null : (
          <p className="empty">
            {archived ? "В архиве нет сюжетов" : t.emptyChats}
          </p>
        )
      ) : (
        <div className="list">
          {d.value.slice(0, first ? 1 : size).map((b) => (
            <button key={b.id} onClick={() => open(b)}>
              {b.pinned ? <Pin /> : <Feather />}
              {b.title}
              <small>{b.model}</small>
            </button>
          ))}
        </div>
      )}
      {!first && (
        <div className="actions">
          {offset > 0 && (
            <button onClick={() => setOffset(offset - size)}>Предыдущие</button>
          )}
          {d.value && d.value.length > size && (
            <button onClick={() => setOffset(offset + size)}>Следующие</button>
          )}
        </div>
      )}
    </>
  );
}
function Rating({ id, refresh }: { id: number; refresh: () => void }) {
  return (
    <label>
      Оценка{" "}
      <select
        defaultValue=""
        aria-label="Оценка персонажа"
        onChange={async (e) => {
          if (e.target.value) {
            try {
              await api("characters/" + id + "/reaction", {
                rating: Number(e.target.value),
              });
              refresh();
            } catch (error) {
              alert(errorText(error));
            }
          }
        }}
      >
        <option value="">Поставить оценку</option>
        {[1, 2, 3, 4, 5].map((x) => (
          <option key={x} value={x}>
            {x} ★
          </option>
        ))}
      </select>
    </label>
  );
}
function Community({
  id,
  comments,
  reload,
}: {
  id: number;
  comments: any[];
  reload: () => void;
}) {
  const [content, set] = useState(""),
    [err, fail] = useState("");
  return (
    <section>
      <h3>Отзывы</h3>
      <form
        onSubmit={async (event) => {
          event.preventDefault();
          try {
            const result = await api("characters/" + id + "/comments", {
              content,
            });
            set("");
            fail(
              result.status === "review" ? "Отзыв отправлен на проверку." : "",
            );
            reload();
          } catch (e) {
            fail(errorText(e));
          }
        }}
      >
        <label>
          Комментарий
          <textarea
            required
            minLength={2}
            maxLength={1000}
            value={content}
            onChange={(e) => set(e.target.value)}
          />
        </label>
        <button disabled={!content.trim()}>Отправить на проверку</button>
      </form>
      {comments.map((comment) => (
        <article key={comment.id}>
          <b>{comment.author}</b>
          <p>{comment.content}</p>
          <time>{new Date(comment.created_at).toLocaleDateString("ru")}</time>
          {comment.status === "published" ? (
            <Report target={"comments/" + comment.id} />
          ) : (
            <small>{t.status.review}</small>
          )}
        </article>
      ))}
      <Report target={"characters/" + id} />
      {err && <p role="status">{err}</p>}
    </section>
  );
}
function Collections({ show }: { show: (id: number) => void }) {
  const d = useData<any[]>("catalog/collections");
  return (
    <>
      {!d.value ? (
        <Wait {...d} />
      ) : (
        d.value.map((set) => (
          <section key={set.id}>
            <h3>{set.name}</h3>
            <p>{set.description}</p>
            <div className="list">
              {set.characters.map((item: any) => (
                <button key={item.id} onClick={() => show(item.id)}>
                  <BookOpen />
                  <span>
                    {item.name}
                    <small>{item.author}</small>
                  </span>
                </button>
              ))}
            </div>
          </section>
        ))
      )}
    </>
  );
}
function AuthorPage({
  self,
  id,
  back,
  show,
}: {
  self: boolean;
  id: number;
  back: () => void;
  show: (id: number) => void;
}) {
  const d = useData<any>("authors/" + id),
    info = d.value;
  const [error, setError] = useState("");
  return !info ? (
    <Wait {...d} />
  ) : (
    <section>
      <button onClick={back}>
        <ChevronLeft />
        Назад
      </button>
      <h2>{info.name}</h2>
      <p>
        {info.followers} подписчиков · {info.characters} персонажей
      </p>
      {!self && (
        <button
          onClick={async () => {
            try {
              await api(
                "authors/" + id + "/follow",
                { following: !info.following },
                "PUT",
              );
              d.reload();
            } catch (e) {
              setError(errorText(e));
            }
          }}
        >
          {info.following ? "Отписаться" : "Подписаться"}
        </button>
      )}
      {error && <p role="alert">{error}</p>}
      <Catalog show={show} view="public" authorFilter={id} />
    </section>
  );
}
function Chat({
  b,
  topUp,
  sync,
  policy,
  close,
  user,
  media,
  changed,
  show,
}: {
  show: (id: number) => void;
  b: Branch;
  topUp: () => void;
  sync: (value: number) => void;
  policy: GenerationPolicy;
  close: () => void;
  user: Person;
  media?: MediaConfig;
  changed: (b: Branch) => void;
}) {
  const voice =
    media?.voices.find((v) => user.settings.voice === v) || media?.voices[0];
  const base = "branches/" + b.id + "/",
    d = useData<any[]>(base + "messages"),
    [text, set] = useState(""),
    [job, busy] = useState<any>(),
    [err, fail] = useState(""),
    [key, change] = useState(crypto.randomUUID()),
    [edited, setEdited] = useState<number>(),
    [memory, mem] = useState(false),
    [settings, configure] = useState(false),
    [publishing, publish] = useState(false),
    [author, setAuthor] = useState(false),
    [direction, setDirection] = useState(""),
    [constraints, setConstraints] = useState(""),
    [pace, setPace] = useState(""),
    [initiative, setInitiative] = useState(3),
    [newTitle, setTitle] = useState(""),
    [relationships, setRelationships] = useState<any>(),
    [models, setModels] = useState<any[]>([]),
    [older, history] = useState<any[]>([]),
    [more, setMore] = useState(true),
    [loading, load] = useState(false),
    [posting, post] = useState(false),
    [connecting, connect] = useState(true),
    [network, offline] = useState(false),
    serial = useRef(0);
  async function previous() {
    const before = older[0]?.id || d.value?.[0]?.id;
    if (!before || loading) return;
    load(true);
    const version = serial.current;
    try {
      const page = await api(base + "messages?before=" + before);
      if (version === serial.current) {
        history((prev) => [...page, ...prev]);
        setMore(page.length === 40);
      }
    } catch (e) {
      fail(errorText(e));
    } finally {
      load(false);
    }
  }
  function refreshMessages() {
    serial.current++;
    history([]);
    setMore(true);
    d.reload();
  }
  useEffect(() => {
    setAuthor(b.settings?.mode === "author");
    setDirection(b.settings?.direction || "");
    setConstraints(b.settings?.constraints || "");
    setPace(b.settings?.pace ?? policy.pace);
    setInitiative(bounded(policy.initiative, b.settings?.initiative));
  }, [b, policy]);
  useEffect(() => {
    let alive = true,
      timer: number;
    async function poll() {
      const current = serial.current;
      try {
        const j = await api(base + "generate");
        if (!alive) return;
        if (current !== serial.current) {
          timer = window.setTimeout(poll, 500);
          return;
        }
        offline(false);
        connect(false);
        if (j?.available != null) sync(j.available);
        if (j && ["pending", "running"].includes(j.status)) {
          busy(j);
          timer = window.setTimeout(poll, j.status === "running" ? 500 : 1000);
        } else {
          if (job || j) refreshMessages();
          busy(null);
          if (j?.status === "failed")
            fail(
              j.error === "model_unavailable"
                ? t.errors.model_unavailable
                : "Ответ не сохранён. Токен не списан.",
            );
        }
      } catch {
        if (!alive) return;
        offline(true);
        timer = window.setTimeout(poll, 2500);
      }
    }
    void poll();
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [base, job?.id, sync]);
  async function send(kind: string) {
    if (posting || job || connecting) return;
    post(true);
    try {
      fail("");
      const j = await api(base + "generate", {
        kind,
        text,
        key,
        message_id: kind === "edit" ? edited : undefined,
      });
      busy(j);
      change(crypto.randomUUID());
      set("");
      setEdited(undefined);
      refreshMessages();
    } catch (e) {
      if (e instanceof ApiError && e.code === "insufficient") topUp();
      else fail(errorText(e));
    } finally {
      post(false);
    }
  }
  async function saveSettings(patch: Record<string, unknown>) {
    try {
      const result = await api(base + "settings", patch, "PATCH");
      changed({ ...b, ...result });
      configure(false);
      fail("");
    } catch (e) {
      fail(errorText(e));
    }
  }
  async function startBranch(model_id: number) {
    try {
      const branch = await api("chats/" + b.chat_id + "/branches", {
        character_id: b.character_id,
        model_id,
        title: newTitle,
      });
      changed(branch);
    } catch (e) {
      fail(errorText(e));
    }
  }
  if (publishing)
    return (
      <>
        <Publish
          base={base}
          messages={[...older, ...(d.value || [])]}
          more={more && d.value?.length === 40}
          previous={previous}
          loading={loading}
          close={() => {
            publish(false);
            configure(false);
          }}
        />
        {err && <p role="alert">{err}</p>}
      </>
    );
  return (
    <>
      <div className="row">
        <button onClick={close}>
          <ChevronLeft />
          {t.nav[2]}
        </button>
        <button
          onClick={() => {
            mem(!memory);
            configure(false);
          }}
        >
          <BookOpen size={17} />
          Память
        </button>
        <button
          aria-label="Настройки ветки"
          title="Настройки ветки"
          onClick={() => {
            configure(!settings);
            mem(false);
          }}
        >
          <Settings2 size={17} />
        </button>
      </div>
      {settings ? (
        <section>
          <label>
            Название
            <input
              value={newTitle || b.title}
              onChange={(e) => setTitle(e.target.value)}
            />
          </label>
          <button onClick={() => saveSettings({ title: newTitle || b.title })}>
            Переименовать
          </button>
          <div className="actions">
            <button onClick={() => saveSettings({ pinned: !b.pinned })}>
              <Pin size={17} />
              {b.pinned ? "Открепить" : "Закрепить"}
            </button>
            <button onClick={() => saveSettings({ archived: !b.archived })}>
              <Archive size={17} />
              {b.archived ? "Вернуть из архива" : "Архивировать"}
            </button>
          </div>
          <button onClick={() => show(b.character_id)}>
            Карточка персонажа
          </button>
          <button
            disabled={!d.value?.length || !!job || posting}
            onClick={() => publish(true)}
          >
            Опубликовать отрывок
          </button>
          <h3>Ответы персонажа</h3>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void saveSettings(
                Object.fromEntries(new FormData(e.currentTarget)),
              );
            }}
          >
            <label>
              Длина ответа
              <select
                name="response_length"
                defaultValue={
                  b.settings?.response_length ?? policy.response_length
                }
              >
                <option value="short">Короткий</option>
                <option value="normal">Обычный</option>
                <option value="long">Развёрнутый</option>
              </select>
            </label>
            <label>
              Стиль
              <input
                name="style"
                maxLength={180}
                defaultValue={b.settings?.style ?? policy.style}
              />
            </label>
            <label>
              Подробность
              <input
                type="range"
                name="detail"
                min={policy.detail.minimum}
                max={policy.detail.maximum}
                defaultValue={bounded(policy.detail, b.settings?.detail)}
              />
            </label>
            <label>
              Темп
              <input
                name="pace"
                maxLength={100}
                value={pace}
                onChange={(e) => setPace(e.target.value)}
              />
            </label>
            <label>
              Инициативность {initiative}
              <input
                name="initiative"
                type="range"
                min={policy.initiative.minimum}
                max={policy.initiative.maximum}
                value={initiative}
                onChange={(e) => setInitiative(Number(e.target.value))}
              />
            </label>
            <button disabled={!!job}>Сохранить параметры</button>
          </form>
          <h3>Режим повествования</h3>
          <div className="switch">
            <button aria-pressed={!author} onClick={() => setAuthor(false)}>
              Отыгрыш
            </button>
            <button aria-pressed={author} onClick={() => setAuthor(true)}>
              Режим автора
            </button>
          </div>
          {author && (
            <>
              <label>
                Направление сцены
                <textarea
                  value={direction}
                  maxLength={700}
                  onChange={(e) => setDirection(e.target.value)}
                />
              </label>
              <small>Темп и инициативность задаются в параметрах ответа.</small>
              <label>
                Ограничения сцены
                <textarea
                  value={constraints}
                  maxLength={700}
                  onChange={(e) => setConstraints(e.target.value)}
                />
              </label>
              <button
                className="primary"
                onClick={() =>
                  saveSettings({
                    mode: "author",
                    direction,
                    pace,
                    initiative,
                    constraints,
                  })
                }
              >
                Сохранить режим автора
              </button>
            </>
          )}
          {!author && (
            <button
              className="primary"
              onClick={() => saveSettings({ mode: "roleplay" })}
            >
              Вернуться к отыгрышу
            </button>
          )}
          <h3>Другая модель</h3>
          <Models onLoaded={setModels} />
          {models.map((m) => (
            <button
              key={m.id}
              onClick={() => {
                if (
                  m.id !== b.model_id &&
                  confirm(
                    "Переключить модель? История сохранится, но стиль и поведение персонажа могут измениться.",
                  )
                )
                  saveSettings({ model_id: m.id, confirm: true });
              }}
            >
              {m.name}
              {m.id === b.model_id ? " · текущая" : ""}
            </button>
          ))}
          <h3>Новая ветка: {b.character}</h3>
          <label>
            Название сюжета
            <input
              value={newTitle}
              onChange={(e) => setTitle(e.target.value)}
            />
          </label>
          {models.map((m) => (
            <button key={m.id} onClick={() => startBranch(m.id)}>
              <GitBranch size={17} />
              {m.name}
            </button>
          ))}
          <Relationships base={base} onLoaded={setRelationships} />
          {relationships?.visible && (
            <>
              <h3>Отношения</h3>
              <p>
                {Object.entries(relationships.levels || {})
                  .map(([k, v]) => k + ": " + v)
                  .join(" · ") || "Пока нет изменений"}
              </p>
              {relationships.events?.map((event: any, i: number) => (
                <p key={i}>{event.reason}</p>
              ))}
            </>
          )}
          <h3>Очистить историю</h3>
          <div className="actions">
            <button
              onClick={async () => {
                if (confirm("Удалить переписку, сохранив воспоминания?")) {
                  try {
                    await api(
                      base + "messages?clear_memory=false",
                      undefined,
                      "DELETE",
                    );
                    refreshMessages();
                    configure(false);
                  } catch (e) {
                    fail(errorText(e));
                  }
                }
              }}
            >
              Оставить память
            </button>
            <button
              onClick={async () => {
                if (
                  confirm("Удалить переписку и все воспоминания этой ветки?")
                ) {
                  try {
                    await api(
                      base + "messages?clear_memory=true",
                      undefined,
                      "DELETE",
                    );
                    refreshMessages();
                    configure(false);
                  } catch (e) {
                    fail(errorText(e));
                  }
                }
              }}
            >
              Удалить всё
            </button>
          </div>
        </section>
      ) : memory ? (
        <Facts base={base} />
      ) : (
        <>
          {!d.value ? (
            <Wait {...d} />
          ) : (
            <>
              {d.value.length === 40 && more && (
                <button disabled={loading} onClick={previous}>
                  {loading ? t.loading : "Более ранние сообщения"}
                </button>
              )}
              {[...older, ...d.value].map((m) => (
                <div key={m.id} className={"bubble " + m.role}>
                  <p>{m.content}</p>
                  {m.role === "assistant" &&
                    user.settings.speech_enabled &&
                    media?.text_to_speech &&
                    voice && <Speech text={m.content} voice={voice} />}
                  {m.role === "user" && (
                    <button
                      title="Исправить сообщение"
                      onClick={() => {
                        set(m.content);
                        change(crypto.randomUUID());
                        setEdited(m.id);
                      }}
                    >
                      <Pencil size={14} />
                    </button>
                  )}
                  {m.role !== "intro" && (
                    <button
                      title="Удалить это сообщение и следующие"
                      onClick={async () => {
                        if (
                          confirm(
                            "Удалить это сообщение и все последующие сообщения этой ветки?",
                          )
                        ) {
                          try {
                            await api(
                              base + "messages/" + m.id,
                              undefined,
                              "DELETE",
                            );
                            refreshMessages();
                          } catch (e) {
                            fail(errorText(e));
                          }
                        }
                      }}
                    >
                      <Trash2 size={14} />
                    </button>
                  )}
                </div>
              ))}
            </>
          )}
          {network && <p role="status">Восстанавливаем соединение…</p>}
          {job && (
            <div role="status" className="bubble assistant">
              <p>{job.preview || "Персонаж отвечает…"}</p>
            </div>
          )}
          {media?.speech_to_text && (
            <VoiceInput
              limit={media.max_upload_bytes}
              onText={(s) => {
                set((prev) => (prev ? prev + " " + s : s));
                change(crypto.randomUUID());
              }}
            />
          )}
          <textarea
            placeholder="Ваше сообщение"
            value={text}
            onChange={(e) => {
              set(e.target.value);
              change(crypto.randomUUID());
            }}
          />
          <div className="row">
            {connecting || posting ? (
              <span role="status">{t.loading}</span>
            ) : job ? (
              <button
                onClick={() =>
                  api(base + "generate/" + job.id, undefined, "DELETE").catch(
                    (e) => fail(errorText(e)),
                  )
                }
              >
                <Square size={17} />
                Остановить
              </button>
            ) : (
              <>
                <button
                  disabled={
                    !d.value?.some(
                      (m) => m.role === "user" || m.role === "assistant",
                    )
                  }
                  title="Другой вариант · 1 токен"
                  onClick={() => send("retry")}
                >
                  <Repeat2 />1
                </button>
                <button
                  disabled={d.value?.at(-1)?.role !== "assistant"}
                  title="Продолжить ответ · 1 токен"
                  onClick={() => send("continue")}
                >
                  <ArrowRight size={17} />
                  Продолжить
                </button>
                <button
                  className="primary"
                  disabled={posting || connecting || !text.trim()}
                  onClick={() => send(edited ? "edit" : "send")}
                >
                  <Send size={17} />
                  Отправить · 1 токен
                </button>
              </>
            )}
          </div>
          {err && <p role="alert">{err}</p>}
        </>
      )}
    </>
  );
}
function Facts({ base }: { base: string }) {
  const d = useData<any[]>(base + "memory");
  return (
    <>
      <button
        onClick={async () => {
          const content = prompt("Что нужно помнить?");
          if (content) {
            await api(base + "memory", { content, pinned: true });
            d.reload();
          }
        }}
      >
        <Plus />
        Закрепить факт
      </button>
      {d.value?.map((m) => (
        <div className="row" key={m.id}>
          <span>{m.content}</span>
          <button
            title="Редактировать воспоминание"
            onClick={async () => {
              const content = prompt("Изменить воспоминание:", m.content);
              if (content?.trim()) {
                try {
                  await api(
                    base + "memory/" + m.id,
                    { content, pinned: m.pinned },
                    "PUT",
                  );
                  d.reload();
                } catch (e) {
                  alert(errorText(e));
                }
              }
            }}
          >
            <Pencil size={16} />
          </button>
          <button
            title="Удалить"
            onClick={async () => {
              await api(base + "memory/" + m.id, undefined, "DELETE");
              d.reload();
            }}
          >
            <Trash2 />
          </button>
        </div>
      ))}
    </>
  );
}
function Models({ onLoaded }: { onLoaded: (models: any[]) => void }) {
  const d = useData<any[]>("models");
  useEffect(() => {
    if (d.value) onLoaded(d.value);
  }, [d.value]);
  return null;
}
function Relationships({
  base,
  onLoaded,
}: {
  base: string;
  onLoaded: (value: any) => void;
}) {
  const d = useData<any>(base + "relationships");
  useEffect(() => {
    if (d.value) onLoaded(d.value);
  }, [d.value]);
  return null;
}
function Wallet({
  c,
  sync,
  compact,
}: {
  c: Config;
  sync: (amount: number) => void;
  compact?: boolean;
}) {
  const [notice, notify] = useState("");
  const [agreed, set] = useState(false),
    [err, fail] = useState(""),
    [waiting, wait] = useState(false);
  const orders = useData<any[]>(compact ? "" : "payments");
  const d = useData<any>("wallet");
  useEffect(() => {
    if (d.value) sync(d.value.balance - d.value.reserved);
  }, [d.value, sync]);
  async function claim(code?: string) {
    wait(true);
    fail("");
    notify("");
    try {
      const result = await api(
        code ? "promos" : "wallet/daily",
        code ? { code } : {},
      );
      notify(result.applied ? "Токены начислены" : "Уже получено");
      d.reload();
    } catch (e) {
      fail(errorText(e));
    } finally {
      wait(false);
    }
  }
  async function buy(tokens: number) {
    wait(true);
    fail("");
    try {
      if (!telegram?.openInvoice) throw Error(t.outside);
      const order = await api("payments", {
        key: crypto.randomUUID(),
        tokens,
        accepted: agreed,
        terms_version: c.terms_version,
      });
      telegram.openInvoice(order.url, () => {
        wait(false);
        d.reload();
        orders.reload();
      });
    } catch (e) {
      wait(false);
      fail(errorText(e));
    }
  }
  return !d.value ? (
    <Wait {...d} />
  ) : (
    <>
      {!compact && <h3>{t.wallet}</h3>}
      <p>
        Баланс: {d.value.balance} · В резерве: {d.value.reserved}
      </p>
      {d.value.daily_tokens > 0 && (
        <button
          disabled={waiting || d.value.daily_claimed}
          onClick={() => claim()}
        >
          {d.value.daily_claimed
            ? "Бонус получен"
            : "Получить ежедневный бонус · +" + d.value.daily_tokens}
        </button>
      )}
      <form
        className="actions"
        onSubmit={(e) => {
          e.preventDefault();
          const code = String(
            new FormData(e.currentTarget).get("code") || "",
          ).trim();
          if (code) claim(code);
        }}
      >
        <label>
          Промокод
          <input
            name="code"
            required
            maxLength={64}
            autoCapitalize="off"
            autoComplete="off"
          />
        </label>
        <button disabled={waiting}>Активировать</button>
      </form>
      {notice && <p role="status">{notice}</p>}
      {d.value.packages.length > 0 && c.terms && (
        <>
          <label className="agree">
            <input
              type="checkbox"
              checked={agreed}
              onChange={(e) => set(e.target.checked)}
            />
            Принимаю{" "}
            <a href={c.terms} target="_blank" rel="noreferrer">
              {t.legal}
            </a>
          </label>
          <div className="actions">
            {d.value.packages.map((p: any) => (
              <button
                key={p.tokens}
                disabled={!agreed || waiting}
                onClick={() => buy(p.tokens)}
              >
                {p.tokens} токенов · {p.stars} Stars
              </button>
            ))}
          </div>
        </>
      )}
      {err && <p role="alert">{err}</p>}
      {orders.value?.map((x) => (
        <p key={x.id}>
          {x.tokens} токенов · {x.amount} Stars · {x.status}
        </p>
      ))}
      {!compact &&
        d.value.history.map((x: any) => (
          <p key={x.id}>
            {x.reason} · {x.amount}
          </p>
        ))}
      {!d.value.packages.length && <p>Пакеты пока недоступны</p>}
    </>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
