// Single-admin auth. Works in the Edge runtime (middleware) and Node (routes):
// only Web Crypto + TextEncoder are used.

export const COOKIE_NAME = "sc_admin";
export const SESSION_TTL_SECONDS = 12 * 60 * 60;

const enc = new TextEncoder();

export function authConfig() {
  const username = process.env.ADMIN_USERNAME ?? "";
  const password = process.env.ADMIN_PASSWORD ?? "";
  const secret = process.env.SESSION_SECRET ?? "";
  const ok = username.length > 0 && password.length >= 8 && secret.length >= 32;
  return { username, password, secret, ok };
}

function b64url(buf: ArrayBuffer): string {
  let s = "";
  for (const b of new Uint8Array(buf)) s += String.fromCharCode(b);
  return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

async function sign(data: string): Promise<string> {
  const { secret, username, password } = authConfig();
  // Binding the signature to the credentials means changing either one logs everyone out.
  const key = await crypto.subtle.importKey(
    "raw",
    enc.encode(`${secret}:${username}:${password}`),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  return b64url(await crypto.subtle.sign("HMAC", key, enc.encode(data)));
}

export function safeEqual(a: string, b: string): boolean {
  // Constant-time for equal lengths; length itself is not secret here (digests).
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

export async function sha256Hex(value: string): Promise<string> {
  const d = await crypto.subtle.digest("SHA-256", enc.encode(value));
  return Array.from(new Uint8Array(d)).map((x) => x.toString(16).padStart(2, "0")).join("");
}

export async function createToken(): Promise<string> {
  const exp = Math.floor(Date.now() / 1000) + SESSION_TTL_SECONDS;
  return `${exp}.${await sign(`v1.${exp}`)}`;
}

export async function verifyToken(token: string | undefined): Promise<boolean> {
  if (!token || !authConfig().ok) return false;
  const [expRaw, sig] = token.split(".");
  const exp = Number(expRaw);
  if (!sig || !Number.isFinite(exp) || exp < Math.floor(Date.now() / 1000)) return false;
  return safeEqual(sig, await sign(`v1.${exp}`));
}

/** Mutating requests must come from our own origin (defence in depth next to SameSite=Strict). */
export function sameOrigin(req: Request): boolean {
  const origin = req.headers.get("origin");
  const host = req.headers.get("host");
  if (!origin || !host) return false;
  try {
    return new URL(origin).host === host;
  } catch {
    return false;
  }
}
