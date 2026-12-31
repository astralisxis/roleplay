import { useEffect, useRef, useState } from "react";
import { Mic, Square, Upload, Volume2, X } from "lucide-react";
import { api, errorText, mediaBlob, uploadMedia, Person, t } from "./shared";

export type MediaConfig = {
  speech_to_text: boolean;
  text_to_speech: boolean;
  voices: string[];
  max_upload_bytes: number;
};
export function VoiceSettings({
  config,
  user,
  reload,
}: {
  config: MediaConfig;
  user: Person;
  reload: () => void;
}) {
  const [pending, setPending] = useState(false),
    [error, fail] = useState("");
  async function save(value: Person["settings"]) {
    setPending(true);
    fail("");
    try {
      await api("users/me", value, "PATCH");
      reload();
    } catch (e) {
      fail(errorText(e));
    } finally {
      setPending(false);
    }
  }
  const voice =
    config.voices.find((v) => v === user.settings.voice) || config.voices[0];
  return (
    <section>
      <h3>Голос</h3>
      {config.text_to_speech ? (
        <>
          <label className="agree">
            <input
              type="checkbox"
              disabled={pending}
              checked={!!user.settings.speech_enabled}
              onChange={(e) =>
                save({ speech_enabled: e.target.checked, voice })
              }
            />
            Озвучивание ответов
          </label>
          {config.voices.length > 1 && (
            <label>
              Голос персонажа
              <select
                disabled={pending}
                value={voice}
                onChange={(e) => save({ voice: e.target.value })}
              >
                {config.voices.map((v) => (
                  <option key={v}>{v}</option>
                ))}
              </select>
            </label>
          )}
        </>
      ) : (
        <p>{t.errors.tts_unconfigured}</p>
      )}
      {error && <p role="alert">{error}</p>}
    </section>
  );
}

export function VoiceInput({
  limit,
  onText,
}: {
  limit: number;
  onText: (s: string) => void;
}) {
  const [status, set] = useState(""),
    [error, fail] = useState("");
  const picker = useRef<HTMLInputElement>(null),
    rec = useRef<MediaRecorder | null>(null),
    alive = useRef(true),
    latest = useRef(onText);
  latest.current = onText;
  const stopTracks = (r: MediaRecorder) =>
    r.stream.getTracks().forEach((t) => t.stop());
  function cancel() {
    const r = rec.current;
    rec.current = null;
    if (r) {
      if (r.state !== "inactive") r.stop();
      stopTracks(r);
    }
    set("");
  }
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      const r = rec.current;
      rec.current = null;
      if (r) {
        r.onstop = null;
        r.ondataavailable = null;
        r.onerror = null;
        stopTracks(r);
      }
    };
  }, []);
  async function submit(file: Blob) {
    fail("");
    set("Распознаём речь…");
    try {
      if (file.size > limit) throw Error(t.errors.media_too_large);
      if (!file.size) throw Error(t.errors.invalid_audio);
      const result = await uploadMedia("media/transcribe", file, "voice");
      if (alive.current) latest.current(result.text);
    } catch (e) {
      if (alive.current) fail(errorText(e));
    } finally {
      if (alive.current) set("");
    }
  }
  async function start() {
    fail("");
    set("Доступ к микрофону…");
    let stream: MediaStream | undefined;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (!alive.current) {
        stream.getTracks().forEach((t) => t.stop());
        return;
      }
      const mimeType = [
        "audio/webm;codecs=opus",
        "audio/mp4",
        "audio/ogg;codecs=opus",
      ].find((v) => MediaRecorder.isTypeSupported(v));
      if (!mimeType) throw Error();
      const r = new MediaRecorder(stream, { mimeType });
      rec.current = r;
      let size = 0;
      const parts: Blob[] = [];
      r.ondataavailable = (e) => {
        if (rec.current !== r) return;
        size += e.data.size;
        if (size > limit) {
          cancel();
          fail(t.errors.media_too_large);
        } else parts.push(e.data);
      };
      r.onerror = () => {
        if (rec.current === r) {
          cancel();
          fail(t.errors.invalid_audio);
        }
      };
      r.onstop = () => {
        stopTracks(r);
        if (rec.current === r) {
          rec.current = null;
          void submit(new Blob(parts, { type: mimeType.split(";")[0] }));
        }
      };
      r.start(500);
      set("Идёт запись");
    } catch {
      stream?.getTracks().forEach((t) => t.stop());
      rec.current = null;
      set("");
      fail("Микрофон недоступен. Проверьте разрешение или загрузите запись.");
    }
  }
  return (
    <div className="actions voice">
      <input
        hidden
        type="file"
        ref={picker}
        accept="audio/webm,audio/ogg,audio/wav,audio/mpeg,audio/mp4"
        onChange={(e) => {
          const f = e.target.files?.[0];
          e.target.value = "";
          if (f) void submit(f);
        }}
      />
      {rec.current ? (
        <>
          <button
            title="Завершить запись"
            onClick={() => {
              const r = rec.current;
              if (r?.state === "recording") r.stop();
            }}
          >
            <Square size={17} />
            Распознать
          </button>
          <button
            title="Отменить запись"
            aria-label="Отменить запись"
            onClick={cancel}
          >
            <X size={17} />
          </button>
        </>
      ) : (
        <>
          <button
            title="Записать голос"
            aria-label="Записать голос"
            disabled={!!status}
            onClick={start}
          >
            <Mic size={17} />
          </button>
          <button
            title="Загрузить аудио"
            aria-label="Загрузить аудио"
            disabled={!!status}
            onClick={() => picker.current?.click()}
          >
            <Upload size={17} />
          </button>
        </>
      )}
      {status && <span role="status">{status}</span>}
      {error && <span role="alert">{error}</span>}
    </div>
  );
}

export function Speech({ text, voice }: { text: string; voice: string }) {
  const [url, setUrl] = useState(""),
    [pending, setPending] = useState(false),
    [error, fail] = useState("");
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [url]);
  async function play() {
    setPending(true);
    fail("");
    try {
      const result = await api("media/speech", { text, voice });
      const blob = await mediaBlob(result.id);
      if (alive.current) setUrl(URL.createObjectURL(blob));
    } catch (e) {
      fail(errorText(e));
    } finally {
      setPending(false);
    }
  }
  return url ? (
    <audio controls autoPlay src={url} aria-label="Озвученный ответ" />
  ) : (
    <>
      <button
        disabled={pending}
        aria-label="Озвучить ответ"
        title="Озвучить ответ"
        onClick={play}
      >
        <Volume2 size={16} />
        {pending && "Готовим озвучку…"}
      </button>
      {error && <span role="alert">{error}</span>}
    </>
  );
}
