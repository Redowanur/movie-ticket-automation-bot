import { NextRequest, NextResponse } from "next/server";
import { sameOrigin } from "@/lib/auth";
import { findMovie, isUuid } from "@/lib/kichole";
import { Target, clearTarget, readTarget, writeTarget } from "@/lib/state";

const DATE = /^\d{4}-\d{2}-\d{2}$/;
const SLUG = /^[a-z0-9-]{1,80}$/;

const bad = (error: string, status = 400) => NextResponse.json({ error }, { status });

/** Turn filesystem failures (usually a PUID/PGID mismatch on ./state) into a readable error. */
async function guarded(fn: () => Promise<NextResponse>): Promise<NextResponse> {
  try {
    return await fn();
  } catch (e) {
    const code = (e as NodeJS.ErrnoException).code;
    console.error("target route failed:", e);
    if (code === "EACCES" || code === "EPERM" || code === "EROFS") {
      return bad("Cannot write the state folder. Set PUID/PGID in .env to the owner of ./state (run `id -u` and `id -g`), then `docker compose up -d --force-recreate`.", 500);
    }
    return bad("Could not save the target: " + (e as Error).message, 500);
  }
}

/** PUT: select a show (full target). PATCH: pause/resume. DELETE: back to the .env default target. */
export const PUT = (req: NextRequest) => guarded(() => putTarget(req));
export const PATCH = (req: NextRequest) => guarded(() => patchTarget(req));
export const DELETE = (req: NextRequest) => guarded(() => deleteTarget(req));

async function putTarget(req: NextRequest) {
  if (!sameOrigin(req)) return bad("bad origin", 403);
  const b = (await req.json().catch(() => null)) as Record<string, unknown> | null;
  if (!b) return bad("invalid JSON");
  if (!isUuid(b.movieId)) return bad("invalid movieId");
  if (typeof b.targetDate !== "string" || !DATE.test(b.targetDate) || Number.isNaN(Date.parse(b.targetDate))) {
    return bad("targetDate must be YYYY-MM-DD");
  }
  const ticketCount = Number(b.ticketCount);
  if (!Number.isInteger(ticketCount) || ticketCount < 1 || ticketCount > 10) return bad("ticketCount must be 1-10");
  const branchSlugs = Array.isArray(b.branchSlugs) ? b.branchSlugs : [];
  if (branchSlugs.length > 12 || !branchSlugs.every((s) => typeof s === "string" && SLUG.test(s))) return bad("invalid branchSlugs");

  // Title/slug come from the real catalogue, never from the client.
  const movie = await findMovie(b.movieId).catch(() => null);
  if (!movie) return bad("movie not found in the Star Cineplex catalogue", 404);

  const target: Target = {
    movieId: movie.id,
    slug: movie.slug,
    title: movie.title,
    targetDate: b.targetDate,
    ticketCount,
    autoLock: b.autoLock !== false,
    branchSlugs: branchSlugs as string[],
    enabled: true,
    armedAt: new Date().toISOString(),
  };
  await writeTarget(target);
  return NextResponse.json({ ok: true, target });
}

async function patchTarget(req: NextRequest) {
  if (!sameOrigin(req)) return bad("bad origin", 403);
  const b = (await req.json().catch(() => null)) as { enabled?: unknown } | null;
  if (typeof b?.enabled !== "boolean") return bad("enabled must be boolean");
  const current = await readTarget();
  if (!current) return bad("no UI-selected show to pause/resume; select a show first", 409);
  const next = { ...current, enabled: b.enabled, ...(b.enabled ? { armedAt: new Date().toISOString() } : {}) };
  await writeTarget(next);
  return NextResponse.json({ ok: true, target: next });
}

async function deleteTarget(req: NextRequest) {
  if (!sameOrigin(req)) return bad("bad origin", 403);
  await clearTarget();
  return NextResponse.json({ ok: true });
}
