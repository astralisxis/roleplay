import { StoryList, Pages } from "./Stories";
import { Editorial } from "./Editorial";
import { createRoot } from "react-dom/client";
import { useEffect, useState } from "react";
import { LockKeyhole, LogOut } from "lucide-react";
import { AccountHistory } from "./AccountHistory";
import { Review } from "./Review";
import { Dashboard } from "./Dashboard";
import { Reconciliation } from "./Operations";
import { Campaigns } from "./Campaigns";
import { SettingsPanel } from "./SettingsPanel";
import {
  api,
  AssetImage,
  session,
  Shell,
  Config,
  Wait,
  useData,
  t,
  errorText,
} from "./shared";
function Admin() {
  const d = useData<Config>("config"),
    c = d.value,
    [inside, set] = useState(false),
    [error, fail] = useState(""),
    [busy, wait] = useState(false);
  useEffect(() => {
    window.addEventListener("expired", () => set(false));
  }, []);
  if (!c) return <Wait {...d} />;
  return (
    <Shell config={c}>
      {inside ? (
        <Panel />
      ) : (
        <main className="login">
          <LockKeyhole size={34} />
          <h2>{t.admin}</h2>
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              const fields = Object.fromEntries(new FormData(e.currentTarget));
              wait(true);
              try {
                const r = await api("admin/auth", fields);
                session(r.token);
                set(true);
              } catch (e) {
                fail(errorText(e));
              } finally {
                wait(false);
              }
            }}
          >
            <label>
              {t.password}
              <input
                name="password"
                type="password"
                autoComplete="current-password"
                required
              />
            </label>
            <label>
              {t.code}
              <input
                name="code"
                inputMode="numeric"
                pattern="[0-9]{6}"
                maxLength={6}
                autoComplete="one-time-code"
                required
              />
            </label>
            <button className="primary" disabled={busy || !c.owner_configured}>
              {t.enter}
            </button>
            {error && <p role="alert">{error}</p>}
            {!c.owner_configured && <p>{t.notConfigured}</p>}
          </form>
        </main>
      )}
    </Shell>
  );
}
function Panel() {
  const [section, tab] = useState(4),
    [q, set] = useState(""),
    [account, expand] = useState<number>(),
    [userPages, pageUsers] = useState<number[]>([]),
    [editorialPage, pageCharacters] = useState(0),
    [err, fail] = useState(""),
    [modelError, modelFail] = useState(""),
    [collectionName, setCollectionName] = useState(""),
    [collectionDescription, setCollectionDescription] = useState(""),
    [collectionCharacters, setCollectionCharacters] = useState("");
  const paths = [
    "admin/users" +
      (q
        ? "?telegram_id=" + q
        : userPages.length
          ? "?before=" + userPages.at(-1)
          : ""),
    "admin/characters?offset=" + editorialPage * 100,
    "admin/audit",
    "admin/models",
    "admin/analytics",
    "admin/moderation",
    "admin/collections",
    "",
    "",
    "admin/media",
    "",
  ];
  const d = useData<any>(section === 4 ? "" : (paths[section] ?? ""));
  async function update(url: string, body: object) {
    const reason = prompt("Причина действия");
    if (!reason) return;
    try {
      await api(
        "admin/" + url,
        { ...body, reason },
        url === "tokens" ? "POST" : "PATCH",
      );
      fail("");
      d.reload();
    } catch (e) {
      fail(errorText(e));
    }
  }
  return (
    <main className="admin">
      <div className="actions">
        {t.sections.map((v, i) => (
          <button
            aria-pressed={i === section}
            onClick={() => {
              tab(i);
              fail("");
              expand(undefined);
            }}
            key={i}
          >
            {v}
          </button>
        ))}
        <button
          title={t.logout}
          onClick={async () => {
            await api("auth/logout", {});
            location.reload();
          }}
        >
          <LogOut />
        </button>
      </div>
      {section === 1 && (
        <>
          <Editorial
            reload={() => {
              pageCharacters(0);
              d.reload();
            }}
          />
          <Pages
            page={editorialPage}
            more={d.value?.length === 100}
            change={pageCharacters}
          />
        </>
      )}
      {section === 0 && (
        <div className="actions">
          <input
            placeholder="Telegram ID"
            inputMode="numeric"
            value={q}
            onChange={(e) => {
              set(e.target.value.replace(/\D/g, ""));
              pageUsers([]);
              expand(undefined);
            }}
          />
          {!!userPages.length && (
            <button onClick={() => pageUsers(userPages.slice(0, -1))}>
              Назад
            </button>
          )}
          {d.value?.length === 50 && (
            <button onClick={() => pageUsers([...userPages, d.value[49].id])}>
              Далее
            </button>
          )}
        </div>
      )}
      {err && <p role="alert">{err}</p>}
      {section === 3 && (
        <>
          <ModelForm reload={d.reload} fail={modelFail} />
          {modelError && <p role="alert">{modelError}</p>}
        </>
      )}
      {section === 6 && (
        <>
          <label>
            Название подборки
            <input
              value={collectionName}
              onChange={(e) => setCollectionName(e.target.value)}
              maxLength={100}
            />
          </label>
          <label>
            Описание
            <input
              value={collectionDescription}
              onChange={(e) => setCollectionDescription(e.target.value)}
              maxLength={500}
            />
          </label>
          <label>
            ID опубликованных персонажей через запятую
            <input
              value={collectionCharacters}
              onChange={(e) => setCollectionCharacters(e.target.value)}
              placeholder="12, 18, 27"
            />
          </label>
          <button
            disabled={!collectionName.trim()}
            onClick={async () => {
              const ids = collectionCharacters.trim()
                ? collectionCharacters.split(",").map((v) => Number(v.trim()))
                : [];
              if (ids.some((v) => !Number.isSafeInteger(v) || v < 1)) {
                fail("Проверьте ID персонажей.");
                return;
              }
              try {
                await api("admin/collections", {
                  name: collectionName,
                  description: collectionDescription,
                  enabled: false,
                  character_ids: ids,
                });
                setCollectionName("");
                setCollectionDescription("");
                setCollectionCharacters("");
                d.reload();
              } catch (e) {
                fail(errorText(e));
              }
            }}
          >
            Создать выключенную подборку
          </button>
        </>
      )}
      {section === 7 && <Review />}
      {section === 5 && (
        <>
          <Review signals />
          <h3>Публичные истории</h3>
          <StoryList />
          <h3>Отзывы и жалобы</h3>
        </>
      )}
      {section === 8 && <Payments />}
      {section === 11 && <Campaigns />}
      {section === 10 ? (
        <SettingsPanel fail={fail} />
      ) : (
        section === 9 &&
        (!d.value ? (
          <Wait {...d} />
        ) : d.value.length === 0 ? (
          <p className="empty">Нет изображений на проверке</p>
        ) : (
          d.value.map((x: any) => (
            <article key={x.id} className="media-review">
              <AssetImage id={x.id} review />
              <div>
                <b>
                  Автор #{x.user_id} · {x.provider || "Загрузка"}
                </b>
                <p>{x.id}</p>
                <time>{new Date(x.created_at).toLocaleString("ru")}</time>
                {x.prompt && <p>{x.prompt}</p>}
                <div className="actions">
                  <button
                    onClick={() =>
                      update("media/" + x.id, { status: "approved" })
                    }
                  >
                    Одобрить
                  </button>
                  <button
                    className="danger"
                    onClick={() =>
                      update("media/" + x.id, { status: "rejected" })
                    }
                  >
                    Отклонить
                  </button>
                </div>
              </div>
            </article>
          ))
        ))
      )}
      {section === 4 ? (
        <Dashboard />
      ) : section >= 7 ? null : !d.value ? (
        <Wait {...d} />
      ) : section === 5 ? (
        d.value.length === 0 ? (
          <p className="empty">Очередь пуста</p>
        ) : (
          d.value.map((x: any) => (
            <article key={x.kind + ":" + x.id}>
              <time>{new Date(x.created_at).toLocaleString("ru")}</time>
              <b>
                {x.kind === "report" ? "Жалоба" : "Комментарий"} · #{x.id}
              </b>
              <p>{x.content}</p>
              {x.character_id && (
                <small>
                  Персонаж #{x.character_id}: {x.character}
                </small>
              )}
              {x.comment_id && (
                <p>
                  Комментарий #{x.comment_id}: {x.comment_text}
                </p>
              )}
              {x.comment_status === "published" && (
                <button
                  onClick={() =>
                    update("moderation/report/" + x.id, {
                      status: "resolved",
                      hide_comment: true,
                    })
                  }
                >
                  Скрыть комментарий и закрыть жалобу
                </button>
              )}
              {(x.kind === "report"
                ? ["resolved", "dismissed"]
                : ["published", "hidden", "rejected"]
              ).map((status) => (
                <button
                  key={status}
                  onClick={async () => {
                    const reason = prompt("Причина решения");
                    if (!reason) return;
                    try {
                      await api(
                        "admin/moderation/" + x.kind + "/" + x.id,
                        { status, reason },
                        "PATCH",
                      );
                      d.reload();
                    } catch (e) {
                      fail(errorText(e));
                    }
                  }}
                >
                  {
                    (
                      {
                        resolved: "Рассмотрено",
                        dismissed: "Отклонить жалобу",
                        published: "Опубликовать",
                        hidden: "Скрыть",
                        rejected: "Отклонить",
                      } as Record<string, string>
                    )[status]
                  }
                </button>
              ))}
            </article>
          ))
        )
      ) : section === 6 ? (
        d.value.map((x: any) => (
          <article key={x.id}>
            <b>{x.name}</b>
            <span>{x.description}</span>
            <span>
              {x.enabled ? "Включена" : "Выключена"} ·{" "}
              {x.character_ids?.length || 0} персонажей
            </span>
            <button
              onClick={async () => {
                const raw = prompt(
                  "ID опубликованных персонажей через запятую",
                  (x.character_ids || []).join(", "),
                );
                if (raw === null) return;
                const ids = raw.trim()
                  ? raw.split(",").map((v: string) => Number(v.trim()))
                  : [];
                if (
                  ids.some((v: number) => !Number.isSafeInteger(v) || v < 1)
                ) {
                  fail("Проверьте ID персонажей.");
                  return;
                }
                try {
                  await api(
                    "admin/collections/" + x.id,
                    {
                      name: x.name,
                      description: x.description,
                      position: x.position,
                      enabled: x.enabled,
                      character_ids: ids,
                    },
                    "PUT",
                  );
                  d.reload();
                } catch (e) {
                  fail(errorText(e));
                }
              }}
            >
              Изменить состав
            </button>
            <button
              onClick={async () => {
                try {
                  await api(
                    "admin/collections/" + x.id,
                    {
                      name: x.name,
                      description: x.description,
                      position: x.position,
                      enabled: !x.enabled,
                      character_ids: x.character_ids || [],
                    },
                    "PUT",
                  );
                  d.reload();
                } catch (e) {
                  fail(errorText(e));
                }
              }}
            >
              {x.enabled ? "Отключить" : "Включить"}
            </button>
          </article>
        ))
      ) : !d.value.length ? (
        <p className="empty">Нет записей</p>
      ) : (
        d.value.map((x: any) => (
          <article key={x.id}>
            {section === 0 ? (
              <>
                <b>
                  {x.name} · {x.telegram_id}
                </b>
                <span>{x.balance} ток.</span>
                <small>
                  #{x.id} ·{" "}
                  {x.status === "active"
                    ? "Активен"
                    : x.status === "blocked"
                      ? "Заблокирован"
                      : "Удаление"}{" "}
                  · Регистрация:{" "}
                  {new Date(x.created_at).toLocaleDateString("ru")} ·
                  Активность:{" "}
                  {x.seen_at ? new Date(x.seen_at).toLocaleString("ru") : "нет"}
                </small>
                <small>
                  Сообщения: {x.messages} · Ответы: {x.answers} · Куплено:{" "}
                  {x.tokens_purchased} · Потрачено: {x.tokens_spent} · Сигналы:{" "}
                  {x.pending_signals}
                </small>
                <button
                  aria-expanded={account === x.id}
                  onClick={() => expand(account === x.id ? undefined : x.id)}
                >
                  Карточка
                </button>
                <button
                  onClick={() =>
                    update("users/" + x.id, {
                      status: x.status === "active" ? "blocked" : "active",
                    })
                  }
                >
                  {x.status === "active" ? "Заблокировать" : "Разблокировать"}
                </button>
                <button
                  onClick={() => {
                    const amount = Number(prompt("Изменение баланса"));
                    if (amount)
                      update("tokens", {
                        amount,
                        user_id: x.id,
                        key: crypto.randomUUID(),
                      });
                  }}
                >
                  Баланс
                </button>
                {account === x.id && (
                  <>
                    {x.status !== "deleting" && (
                      <form
                        className="actions"
                        onSubmit={(e) => {
                          e.preventDefault();
                          const segments = String(
                            new FormData(e.currentTarget).get("segments") || "",
                          )
                            .split(/[,\s]+/)
                            .filter(Boolean);
                          void update("users/" + x.id + "/segments", {
                            segments,
                          });
                        }}
                      >
                        <label>
                          {t.segments}
                          <input
                            name="segments"
                            placeholder="beta, studio"
                            autoCapitalize="none"
                            spellCheck={false}
                            defaultValue={x.model_segments.join(", ")}
                            maxLength={1086}
                          />
                        </label>
                        <button>{t.updateSegments}</button>
                      </form>
                    )}
                    <AccountHistory uid={x.id} />
                  </>
                )}
              </>
            ) : section === 1 ? (
              <>
                <Editorial hero={x} reload={d.reload} />
              </>
            ) : section === 3 ? (
              <>
                <b>{x.name}</b>
                <span>{x.remote_id}</span>
                <span>
                  {x.segment === "all"
                    ? t.everyone
                    : t.segment + ": " + x.segment}
                </span>
                <span>{x.enabled ? "Включена" : "Выключена"}</span>
                <ModelForm model={x} reload={d.reload} fail={modelFail} />
              </>
            ) : (
              <>
                <time>{new Date(x.created_at).toLocaleString("ru")}</time>
                <b>
                  {x.actor} · {x.action}
                </b>
                <span>{x.target}</span>
                <span>{x.reason}</span>
              </>
            )}
          </article>
        ))
      )}
    </main>
  );
}
function ModelForm({
  model,
  reload,
  fail,
}: {
  model?: any;
  reload: () => void;
  fail: (s: string) => void;
}) {
  const [pending, wait] = useState(false);
  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget,
      f = new FormData(form);
    wait(true);
    fail("");
    try {
      await api(
        "admin/models",
        {
          ...Object.fromEntries(f),
          enabled: f.has("enabled"),
          streaming: f.has("streaming"),
          input_per_million: f.get("input_per_million") || null,
          output_per_million: f.get("output_per_million") || null,
        },
        "PUT",
      );
      if (!model) form.reset();
      reload();
    } catch (e) {
      fail(errorText(e));
    } finally {
      wait(false);
    }
  }
  return (
    <details>
      <summary>{model ? "Настроить модель" : "Новая модель"}</summary>
      <form onSubmit={submit}>
        <label>
          Название
          <input
            name="name"
            maxLength={80}
            defaultValue={model?.name}
            required
          />
        </label>
        <label>
          ID модели
          <input
            name="remote_id"
            defaultValue={model?.remote_id}
            readOnly={!!model}
            maxLength={180}
            required
          />
        </label>
        <label>
          Описание
          <textarea
            name="description"
            defaultValue={model?.description}
            maxLength={500}
          />
        </label>
        <label>
          Провайдер
          <input
            name="provider"
            defaultValue={model?.capabilities.provider}
            maxLength={80}
          />
        </label>
        <label>
          {t.segment}
          <input
            name="segment"
            defaultValue={model?.segment ?? "all"}
            required
            title={t.segmentFormat}
            pattern="[a-z][a-z0-9_\-]{0,31}"
            autoCapitalize="none"
            maxLength={32}
          />
          <small>all · {t.everyone}</small>
        </label>
        <label>
          Ориентировочная скорость
          <input
            name="speed"
            defaultValue={model?.capabilities.speed}
            maxLength={60}
          />
        </label>
        <label>
          Порядок
          <input
            type="number"
            name="position"
            defaultValue={model?.position ?? 0}
            required
          />
        </label>
        <label>
          Лимит контекста, байт
          <input
            type="number"
            name="context_bytes"
            min={2000}
            max={500000}
            defaultValue={model?.limits.context_bytes ?? 24000}
            required
          />
        </label>
        <label>
          Максимум токенов ответа
          <input
            type="number"
            name="output"
            min={16}
            max={16384}
            defaultValue={model?.limits.output ?? 800}
            required
          />
        </label>
        <label>
          Цена миллиона входных токенов
          <input
            type="number"
            min="0"
            step="any"
            name="input_per_million"
            defaultValue={model?.cost.input_per_million}
          />
        </label>
        <label>
          Цена миллиона выходных токенов
          <input
            type="number"
            min="0"
            step="any"
            name="output_per_million"
            defaultValue={model?.cost.output_per_million}
          />
        </label>
        <label className="agree">
          <input
            type="checkbox"
            name="streaming"
            defaultChecked={model?.capabilities.streaming}
          />
          Потоковая выдача
        </label>
        <label className="agree">
          <input
            type="checkbox"
            name="enabled"
            defaultChecked={model?.enabled}
          />
          Доступна пользователям
        </label>
        <button disabled={pending}>Сохранить модель</button>
      </form>
    </details>
  );
}
function Payments() {
  const d = useData<any[]>("admin/payments"),
    p = useData<any[]>("admin/payments/packages"),
    [error, fail] = useState("");
  return (
    <section>
      {error && <p role="alert">{error}</p>}
      {d.value && <Reconciliation />}
      <h3>Пакеты токенов</h3>
      {!p.value ? (
        <Wait {...p} />
      ) : (
        p.value.map((pack) => (
          <article key={pack.tokens}>
            <b>{pack.tokens} токенов</b>
            <label>
              Цена в Stars
              <input
                type="number"
                min={1}
                max={1000000}
                defaultValue={pack.stars ?? ""}
                id={"price-" + pack.tokens}
              />
            </label>
            <button
              onClick={async () => {
                const input = document.getElementById(
                  "price-" + pack.tokens,
                ) as HTMLInputElement;
                const stars = Number(input.value);
                if (!Number.isSafeInteger(stars) || stars < 1) {
                  fail("Введите целую цену в Stars.");
                  return;
                }
                try {
                  await api(
                    "admin/payments/packages/" + pack.tokens,
                    { stars },
                    "PUT",
                  );
                  p.reload();
                } catch (e) {
                  fail(errorText(e));
                }
              }}
            >
              Сохранить цену
            </button>
          </article>
        ))
      )}
      <h3>Заказы</h3>
      {!d.value ? (
        <Wait {...d} />
      ) : d.value.length === 0 ? (
        <p className="empty">Платежей пока нет</p>
      ) : (
        d.value.map((x) => (
          <article key={x.id}>
            <time>{new Date(x.created_at).toLocaleString("ru")}</time>
            <b>
              {x.tokens} токенов · {x.amount} Stars · {x.status}
            </b>
            <span>
              Пользователь #{x.user_id} · {x.currency}
            </span>
            <small>{x.id}</small>
            {x.status === "paid" && (
              <button
                onClick={async () => {
                  if (!confirm("Запросить возврат этого платежа в Telegram?"))
                    return;
                  try {
                    await api("admin/payments/" + x.id + "/refund", {});
                  } catch (e) {
                    fail(errorText(e));
                  } finally {
                    d.reload();
                  }
                }}
              >
                Вернуть платеж
              </button>
            )}
          </article>
        ))
      )}
    </section>
  );
}
createRoot(document.getElementById("root")!).render(<Admin />);
