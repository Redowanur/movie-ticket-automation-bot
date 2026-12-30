const API = process.env.API_BASE ?? "https://api.kichole.com";
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export const isUuid = (v: unknown): v is string => typeof v === "string" && UUID.test(v);

type Localized = string | { en?: string; bn?: string } | null | undefined;
const loc = (v: Localized) => (typeof v === "string" ? v : v?.en || v?.bn || "");

export type Movie = {
  id: string;
  slug: string;
  title: string;
  titleBn: string;
  posterUrl: string;
  duration: number;
  releaseDate: string;
  genres: string[];
  language: string;
  formats: string[];
  certificate: string;
  listing: "on-sale" | "coming-soon";
};

const cache = new Map<string, { at: number; data: unknown }>();
async function get<T>(path: string, ttlMs: number): Promise<T> {
  const hit = cache.get(path);
  if (hit && Date.now() - hit.at < ttlMs) return hit.data as T;
  const res = await fetch(`${API}${path}`, {
    cache: "no-store",
    headers: { Accept: "application/json" },
    signal: AbortSignal.timeout(8000),
  });
  if (!res.ok) throw new Error(`Star Cineplex API ${res.status}`);
  const data = (await res.json()) as T;
  cache.set(path, { at: Date.now(), data });
  return data;
}

/* eslint-disable @typescript-eslint/no-explicit-any */
function slim(m: any, listing: Movie["listing"]): Movie {
  return {
    id: String(m.id),
    slug: String(m.slug ?? ""),
    title: loc(m.title),
    titleBn: typeof m.title === "object" ? m.title?.bn ?? "" : "",
    posterUrl: String(m.posterUrl ?? ""),
    duration: Number(m.duration ?? 0),
    releaseDate: String(m.localReleaseDate ?? m.releaseDate ?? ""),
    genres: Array.isArray(m.genres) ? m.genres.map(String) : [],
    language: String(m.language ?? ""),
    formats: Array.isArray(m.formats) ? m.formats.map(String) : [],
    certificate: String(m.certificate ?? ""),
    listing,
  };
}

export async function listMovies(): Promise<{ onSale: Movie[]; comingSoon: Movie[] }> {
  const [on, soon] = await Promise.all([
    get<any[]>("/catalog/api/movies?listing=on-sale", 10_000),
    get<any[]>("/catalog/api/movies?listing=coming-soon", 10_000),
  ]);
  return { onSale: on.map((m) => slim(m, "on-sale")), comingSoon: soon.map((m) => slim(m, "coming-soon")) };
}

export async function findMovie(id: string): Promise<Movie | null> {
  const { onSale, comingSoon } = await listMovies();
  return [...onSale, ...comingSoon].find((m) => m.id === id) ?? null;
}

export async function listVenues(): Promise<{ id: string; slug: string; name: string; city: string }[]> {
  const v = await get<any[]>("/catalog/api/venues", 60_000);
  return v.map((x) => ({ id: String(x.id), slug: String(x.slug), name: loc(x.name), city: String(x.cityName ?? "") }));
}

export async function showDates(movieId: string) {
  const shows = await get<any[]>(`/inventory/api/shows?movieId=${movieId}`, 5_000);
  const byDate = new Map<string, { shows: number; seats: number }>();
  for (const s of shows) {
    if (String(s.status).toLowerCase() === "cancelled") continue;
    const d = String(s.date);
    const e = byDate.get(d) ?? { shows: 0, seats: 0 };
    e.shows += 1;
    e.seats += Number(s.availableSeats ?? 0);
    byDate.set(d, e);
  }
  return [...byDate.entries()].sort(([a], [b]) => a.localeCompare(b)).map(([date, v]) => ({ date, ...v }));
}
