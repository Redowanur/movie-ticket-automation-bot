"use client";
import { useCallback, useEffect, useMemo, useState } from "react";

type Movie = {
  id: string; slug: string; title: string; titleBn: string; posterUrl: string; duration: number;
  releaseDate: string; genres: string[]; language: string; formats: string[]; certificate: string;
  listing: "on-sale" | "coming-soon";
};
type Venue = { id: string; slug: string; name: string; city: string };
type DateInfo = { date: string; shows: number; seats: number };
type Target = {
  movieId: string; title: string; targetDate: string; ticketCount: number; autoLock: boolean;
  branchSlugs: string[]; enabled: boolean;
};
type Hold = { show_id: string; seat_labels: string[]; expires_at: string };
type Status = {
  updatedAt: string; source: "ui" | "env"; enabled: boolean; dryRun: boolean; target: Target;
  lastTickMs?: number; lastError?: string;
  stats?: { shows?: number; onDate?: number; sellable?: number; bestSeat?: string | null };
  session?: { available: boolean; expired: boolean }; holds?: Hold[];
  latencyMs?: Record<string, number>;
};

async function api<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    ...init,
    headers: init?.body ? { "Content-Type": "application/json" } : undefined,
  });
  if (res.status === 401) { window.location.replace("/login"); throw new Error("signed out"); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error((data as { error?: string }).error ?? `HTTP ${res.status}`);
  return data as T;
}

export default function Dashboard() {
  const [movies, setMovies] = useState<{ onSale: Movie[]; comingSoon: Movie[] } | null>(null);
  const [tab, setTab] = useState<"on-sale" | "coming-soon">("on-sale");
  const [q, setQ] = useState("");
  const [status, setStatus] = useState<{ status: Status | null; target: Target | null } | null>(null);
  const [picked, setPicked] = useState<Movie | null>(null);
  const [toast, setToast] = useState("");
  const [error, setError] = useState("");

  const loadMovies = useCallback(() => {
    api<{ onSale: Movie[]; comingSoon: Movie[] }>("/api/movies").then(setMovies).catch((e) => setError(e.message));
  }, []);
  const loadStatus = useCallback(() => {
    api<{ status: Status | null; target: Target | null }>("/api/status").then(setStatus).catch(() => {});
  }, []);

  useEffect(() => {
    loadMovies();
    loadStatus();
    const a = setInterval(loadStatus, 3000);
    const b = setInterval(loadMovies, 60000);
    return () => { clearInterval(a); clearInterval(b); };
  }, [loadMovies, loadStatus]);

  const list = useMemo(() => {
    const src = (tab === "on-sale" ? movies?.onSale : movies?.comingSoon) ?? [];
    const term = q.trim().toLowerCase();
    if (!term) return src;
    return src.filter((m) =>
      [m.title, m.titleBn, m.slug, m.language, m.releaseDate, ...m.genres].join(" ").toLowerCase().includes(term));
  }, [movies, tab, q]);

  const flash = (msg: string) => { setToast(msg); setTimeout(() => setToast(""), 3500); };
  const act = async (fn: () => Promise<unknown>, ok: string) => {
    try { await fn(); flash(ok); loadStatus(); } catch (e) { flash((e as Error).message); }
  };

  const st = status?.status;
  const online = st ? Date.now() - Date.parse(st.updatedAt) < 20000 : false;
  const activeId = st?.target.movieId;

  return (
    <main className="wrap">
      <header className="top">
        <h1>Ticket bot</h1>
        <button className="ghost" onClick={async () => { await api("/api/logout", { method: "POST" }); window.location.replace("/login"); }}>
          Sign out
        </button>
      </header>

      <section className="card status">
        <div className="row">
          <span className={`dot ${online ? (st?.enabled ? "ok" : "warn") : "bad"}`} />
          <strong>{!st ? "No status yet — is the bot running?" : !online ? "Bot offline" : st.enabled ? "Bot running" : "Paused"}</strong>
          {st?.dryRun && <span className="pill warn">DRY RUN</span>}
          {st && <span className="pill">{st.source === "ui" ? "target from UI" : "target from .env default"}</span>}
        </div>
        {st && (
          <>
            <p className="target">
              🎯 <b>{st.target.title}</b> on <b>{st.target.targetDate}</b> · {st.target.ticketCount} seat(s) ·
              auto-lock {st.target.autoLock ? "on" : "off"}
              {st.target.branchSlugs.length > 0 && <> · branches: {st.target.branchSlugs.join(" → ")}</>}
            </p>
            <div className="grid">
              <Stat label="Shows on date" value={st.stats?.onDate ?? "–"} />
              <Stat label="Sellable now" value={st.stats?.sellable ?? "–"} />
              <Stat label="Session" value={!st.session?.available ? "none" : st.session.expired ? "EXPIRED" : "ok"} bad={!st.session?.available || st.session?.expired} />
              <Stat label="Poll" value={st.lastTickMs != null ? `${st.lastTickMs} ms` : "–"} />
            </div>
            {st.stats?.bestSeat && <p className="muted">Best seat right now: {st.stats.bestSeat}</p>}
            {(st.holds ?? []).map((h) => (
              <p key={h.show_id} className="hold">🔒 Holding <b>{h.seat_labels.join(", ")}</b> until {new Date(h.expires_at).toLocaleTimeString()}</p>
            ))}
            {st.lastError && <p className="err">Last error: {st.lastError}</p>}
            <div className="row actions">
              {status?.target && (
                <button onClick={() => act(() => api("/api/target", { method: "PATCH", body: JSON.stringify({ enabled: !st.enabled }) }), st.enabled ? "Paused" : "Resumed")}>
                  {st.enabled ? "Pause" : "Resume"}
                </button>
              )}
              {status?.target && (
                <button className="ghost" onClick={() => confirm("Remove the UI selection and go back to the .env default target?") &&
                  act(() => api("/api/target", { method: "DELETE" }), "Reverted to .env default")}>
                  Reset to default
                </button>
              )}
            </div>
          </>
        )}
      </section>

      <section>
        <div className="bar">
          <div className="tabs">
            <button className={tab === "on-sale" ? "on" : ""} onClick={() => setTab("on-sale")}>On sale {movies && <i>{movies.onSale.length}</i>}</button>
            <button className={tab === "coming-soon" ? "on" : ""} onClick={() => setTab("coming-soon")}>Coming soon {movies && <i>{movies.comingSoon.length}</i>}</button>
          </div>
          <input className="search" placeholder="Search title, genre, date…" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        {error && <p className="err">Could not load shows: {error}</p>}
        {!movies && !error && <p className="muted">Loading…</p>}
        <div className="movies">
          {list.map((m) => (
            <article key={m.id} className={`movie ${m.id === activeId ? "active" : ""}`}>
              {/* eslint-disable-next-line @next/next/no-img-element */}
              {m.posterUrl ? <img src={m.posterUrl} alt="" loading="lazy" /> : <div className="noimg" />}
              <div className="info">
                <h3>{m.title}</h3>
                <p className="muted">
                  {m.releaseDate || "TBA"} · {m.duration ? `${m.duration} min` : "—"} · {m.language.toUpperCase()} {m.certificate && `· ${m.certificate}`}
                </p>
                <p className="muted">{m.genres.join(", ")} {m.formats.length > 0 && `· ${m.formats.join("/")}`}</p>
                <button onClick={() => setPicked(m)}>{m.id === activeId ? "Edit automation" : "Automate this show"}</button>
              </div>
            </article>
          ))}
          {movies && list.length === 0 && <p className="muted">No shows match.</p>}
        </div>
      </section>

      {picked && (
        <Picker movie={picked} current={status?.target?.movieId === picked.id ? status.target : null}
          defaults={status?.status?.target ?? null} onClose={() => setPicked(null)}
          onSaved={() => { setPicked(null); flash(`Bot is now chasing “${picked.title}”`); loadStatus(); }} />
      )}
      {toast && <div className="toast">{toast}</div>}
    </main>
  );
}

function Stat({ label, value, bad }: { label: string; value: string | number; bad?: boolean }) {
  return <div className="stat"><span>{label}</span><b className={bad ? "err" : ""}>{value}</b></div>;
}

function Picker({ movie, current, defaults, onClose, onSaved }: {
  movie: Movie; current: Target | null; defaults: Target | null; onClose: () => void; onSaved: () => void;
}) {
  const [info, setInfo] = useState<{ dates: DateInfo[]; venues: Venue[] } | null>(null);
  const [date, setDate] = useState(current?.targetDate ?? movie.releaseDate ?? "");
  const [count, setCount] = useState(current?.ticketCount ?? defaults?.ticketCount ?? 2);
  const [autoLock, setAutoLock] = useState(current?.autoLock ?? true);
  const [branches, setBranches] = useState<string[]>(current?.branchSlugs ?? defaults?.branchSlugs ?? []);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => {
    api<{ dates: DateInfo[]; venues: Venue[] }>(`/api/shows?movieId=${movie.id}`).then((d) => {
      setInfo(d);
      if (!current && d.dates.length && !d.dates.some((x) => x.date === date)) {
        const today = new Date().toISOString().slice(0, 10);
        setDate((d.dates.find((x) => x.date >= today) ?? d.dates[0]).date);
      }
    }).catch((e) => setErr(e.message));
  }, [movie.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const move = (i: number, d: -1 | 1) => setBranches((b) => {
    const n = [...b]; const j = i + d; if (j < 0 || j >= n.length) return b;
    [n[i], n[j]] = [n[j], n[i]]; return n;
  });
  const name = (slug: string) => info?.venues.find((v) => v.slug === slug)?.name ?? slug;
  const unpicked = (info?.venues ?? []).filter((v) => !branches.includes(v.slug));

  async function save() {
    setBusy(true); setErr("");
    try {
      await api("/api/target", { method: "PUT", body: JSON.stringify({
        movieId: movie.id, targetDate: date, ticketCount: count, autoLock, branchSlugs: branches }) });
      onSaved();
    } catch (e) { setErr((e as Error).message); setBusy(false); }
  }

  return (
    <div className="overlay" onClick={onClose}>
      <div className="drawer card" onClick={(e) => e.stopPropagation()}>
        <h2>{movie.title}</h2>
        <p className="muted">{movie.listing === "coming-soon" ? `Coming soon · releases ${movie.releaseDate}` : "On sale"}</p>

        <label>Date to book
          <input type="date" value={date} onChange={(e) => setDate(e.target.value)} required />
        </label>
        {info && info.dates.length > 0 && (
          <div className="chips">
            {info.dates.slice(0, 10).map((d) => (
              <button key={d.date} type="button" className={`chip ${d.date === date ? "on" : ""}`} onClick={() => setDate(d.date)}>
                {d.date.slice(5)} <small>{d.shows} shows</small>
              </button>
            ))}
          </div>
        )}
        {info && info.dates.length === 0 && <p className="muted">No shows published yet — the bot will wait for this date.</p>}

        <label>Number of seats
          <input type="number" min={1} max={10} value={count} onChange={(e) => setCount(Number(e.target.value))} />
        </label>

        <label className="check"><input type="checkbox" checked={autoLock} onChange={(e) => setAutoLock(e.target.checked)} />
          Auto-lock the best centre seats when available</label>

        <div>
          <b>Branch priority</b> <span className="muted">(top = first choice; none = any branch)</span>
          <ol className="branches">
            {branches.map((s, i) => (
              <li key={s}><span>{name(s)}</span>
                <button type="button" onClick={() => move(i, -1)} disabled={i === 0}>↑</button>
                <button type="button" onClick={() => move(i, 1)} disabled={i === branches.length - 1}>↓</button>
                <button type="button" onClick={() => setBranches(branches.filter((x) => x !== s))}>✕</button>
              </li>
            ))}
          </ol>
          {unpicked.length > 0 && (
            <select value="" onChange={(e) => e.target.value && setBranches([...branches, e.target.value])}>
              <option value="">+ add a branch…</option>
              {unpicked.map((v) => <option key={v.id} value={v.slug}>{v.name}</option>)}
            </select>
          )}
        </div>

        {err && <p className="err">{err}</p>}
        <div className="row actions">
          <button onClick={save} disabled={busy || !date}>{busy ? "Saving…" : "Start automation"}</button>
          <button className="ghost" onClick={onClose}>Cancel</button>
        </div>
        <p className="muted small">The bot picks this up within a couple of seconds, no restart. It sends two Telegram messages: tickets available, and seats held.</p>
      </div>
    </div>
  );
}
