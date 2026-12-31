import { useEffect, useState } from "react";
import { BookOpen, Monitor, Moon, Sun, RotateCw } from "lucide-react";
import "@fontsource/manrope/400.css";
import "@fontsource/manrope/600.css";
import "@fontsource/manrope/700.css";
import "@fontsource/lora/500.css";
import "./theme.css";
import strings from "./ru.json";
export const t = strings;
export type Scale = { minimum: number; default: number; maximum: number };
export type GenerationPolicy = {
  detail: Scale;
  initiative: Scale;
  response_length: string;
  style: string;
  pace: string;
};
export type Config = {
  generation_policy: GenerationPolicy;
  brand: string;
  age_text: string;
  age_version: string;
  terms: string;
  terms_version: string;
  privacy: string;
  support: string;
  bot: string;
  configured: boolean;
  owner_configured: boolean;
  local: boolean;
  character_builder: boolean;
};
export type Person = {
  id: number;
  name: string;
  balance: number;
  reserved: number;
  settings: {
    theme?: string;
    speech_enabled?: boolean;
    voice?: string;
    generation?: {
      style?: string;
      pace?: string;
      response_length?: string;
      initiative?: number;
      detail?: number;
    };
  };
  avatar?: string;
  telegram_id: number;
  status: string;
};
export type Hero = {
  id: number;
  name: string;
  version: number;
  description: string;
  status: string;
  author: string;
  author_id: number;
  favorite: boolean;
  liked: boolean;
  likes: number;
  comments_count: number;
  viewers: number;
  pinned: boolean;
  popular_badge: boolean;
  featured: boolean;
  visibility: string;
  profile: Record<string, any>;
  launches: number;
  rating: number | null;
};
export const telegram = (window as any).Telegram?.WebApp;
let token = "";
export function session(value: string) {
  token = value;
}
export class ApiError extends Error {
  constructor(readonly code: string) {
    super((t.errors as Record<string, string>)[code] || t.error);
  }
}
export async function api(
  url: string,
  data?: unknown,
  method = data ? "POST" : "GET",
) {
  const res = await fetch("/api/v1/" + url, {
    method,
    headers: {
      ...(token ? { Authorization: "Bearer " + token } : {}),
      ...(data ? { "Content-Type": "application/json" } : {}),
    },
    body: data ? JSON.stringify(data) : undefined,
    signal: AbortSignal.timeout(url.startsWith("media/") ? 105000 : 15000),
  });
  const body = await res.json();
  if (!res.ok) {
    if (res.status === 401 && token) {
      token = "";
      window.dispatchEvent(new Event("expired"));
    }
    throw new ApiError(body.detail);
  }
  return body;
}
export async function uploadMedia(url: string, file: Blob, filename: string) {
  const form = new FormData();
  form.append("file", file, filename);
  const res = await fetch("/api/v1/" + url, {
    method: "POST",
    headers: token ? { Authorization: "Bearer " + token } : {},
    body: form,
    signal: AbortSignal.timeout(105000),
  });
  const body = await res.json();
  if (!res.ok)
    throw Error((t.errors as Record<string, string>)[body.detail] || t.error);
  return body;
}
export async function mediaBlob(id: string, review = false) {
  const path = review
    ? "admin/media/" + encodeURIComponent(id) + "/preview"
    : "media/assets/" + encodeURIComponent(id);
  const res = await fetch("/api/v1/" + path, {
    headers: token ? { Authorization: "Bearer " + token } : {},
    signal: AbortSignal.timeout(30000),
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw Error((t.errors as Record<string, string>)[body.detail] || t.error);
  }
  return res.blob();
}
export function AssetImage({
  id,
  review = false,
}: {
  id?: string;
  review?: boolean;
}) {
  const [failed, fail] = useState(false);
  const [src, set] = useState("");
  useEffect(() => {
    let alive = true;
    let current = "";
    set("");
    if (!id) return;
    fail(false);
    mediaBlob(id, review)
      .then((blob) => {
        const next = URL.createObjectURL(blob);
        if (alive) {
          current = next;
          set(next);
        } else URL.revokeObjectURL(next);
      })
      .catch(() => {
        if (alive) fail(true);
      });
    return () => {
      alive = false;
      if (current) URL.revokeObjectURL(current);
    };
  }, [id, review]);
  if (review && !src)
    return (
      <span role="status">{failed ? "Изображение недоступно" : t.loading}</span>
    );
  return src ? (
    <img className="character-image" src={src} alt="Иллюстрация персонажа" />
  ) : null;
}
export function errorText(e: unknown) {
  return !navigator.onLine
    ? t.offline
    : e instanceof Error && !(e instanceof TypeError)
      ? e.message
      : t.error;
}
export function useData<T>(url: string) {
  const [result, set] = useState<{
      url: string;
      version: number;
      value?: T;
      err: string;
    }>(),
    [version, refresh] = useState(0);
  useEffect(() => {
    if (!url) return;
    let alive = true;
    api(url)
      .then((value) => alive && set({ url, version, value, err: "" }))
      .catch((e) => alive && set({ url, version, err: errorText(e) }));
    return () => {
      alive = false;
    };
  }, [url, version]);
  const current =
    result?.url === url && result.version === version ? result : undefined;
  return {
    value: current?.value,
    err: current?.err ?? "",
    reload: () => refresh((v) => v + 1),
  };
}
export function Wait({ err, reload }: { err: string; reload: () => void }) {
  return err ? (
    <div className="notice" role="alert">
      {err}
      <button onClick={reload}>
        <RotateCw size={16} />
        {t.retry}
      </button>
    </div>
  ) : (
    <div role="status" className="skeleton" aria-label={t.loading} />
  );
}
export function Shell({
  children,
  config,
  signed = false,
}: {
  children: React.ReactNode;
  config: Config;
  signed?: boolean;
}) {
  const [theme, change] = useState(
    localStorage.getItem("appearance") || "system",
  );
  const [online, net] = useState(navigator.onLine);
  useEffect(() => {
    const sync = () => net(navigator.onLine);
    window.addEventListener("offline", sync);
    window.addEventListener("online", sync);
    return () => {
      window.removeEventListener("offline", sync);
      window.removeEventListener("online", sync);
    };
  }, []);
  useEffect(() => {
    const media = matchMedia("(prefers-color-scheme: dark)");
    const apply = () =>
      (document.documentElement.dataset.theme =
        theme === "system"
          ? telegram?.colorScheme || (media.matches ? "dark" : "light")
          : theme);
    apply();
    media.addEventListener("change", apply);
    telegram?.onEvent("themeChanged", apply);
    return () => {
      media.removeEventListener("change", apply);
      telegram?.offEvent("themeChanged", apply);
    };
  }, [theme]);
  return (
    <>
      <header>
        <div className="brand">
          <BookOpen size={28} strokeWidth={1.8} />
          {config.brand}
        </div>
        <div className="switch">
          {[Monitor, Sun, Moon].map((Icon, i) => {
            const key = ["system", "light", "dark"][i];
            return (
              <button
                key={key}
                aria-label={t.themes[i]}
                title={t.themes[i]}
                aria-pressed={theme === key}
                onClick={() => {
                  localStorage.setItem("appearance", key);
                  change(key);
                  if (signed)
                    api("users/me", { theme: key }, "PATCH").catch(() => {});
                }}
              >
                <Icon size={17} />
              </button>
            );
          })}
        </div>
      </header>
      {!online && <aside>{t.offline}</aside>}
      {children}
    </>
  );
}
