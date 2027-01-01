import { createHash, randomBytes, timingSafeEqual } from "node:crypto";

const SECRET_BYTES = 32;
const SESSION_COOKIE = "__Host-rcat_session";
const SESSION_MAX_AGE_SECONDS = 12 * 60 * 60;

export function newOpaqueSecret(): string {
  return randomBytes(SECRET_BYTES).toString("base64url");
}

export function digestOpaqueSecret(secret: string): Buffer {
  if (typeof secret !== "string" || !/^[A-Za-z0-9_-]{43}$/.test(secret)) {
    throw new Error("Invalid opaque secret format");
  }
  const decoded = Buffer.from(secret, "base64url");
  if (decoded.length !== SECRET_BYTES) {
    throw new Error("Invalid opaque secret length");
  }
  return createHash("sha256").update(decoded).digest();
}

export function constantTimeDigestMatch(
  stored: Buffer,
  candidateSecret: string,
): boolean {
  if (stored.length !== 32) {
    return false;
  }
  try {
    const actual = digestOpaqueSecret(candidateSecret);
    return timingSafeEqual(stored, actual);
  } catch {
    return false;
  }
}

const HOST_COOKIE_POLICIES = {
  [SESSION_COOKIE]: { httpOnly: true, maxAge: SESSION_MAX_AGE_SECONDS },
  "__Host-rcat_csrf": { httpOnly: false, maxAge: SESSION_MAX_AGE_SECONDS },
  "__Host-rcat_google_state": { httpOnly: true, maxAge: 5 * 60 },
  "__Host-rcat_google_nonce": { httpOnly: true, maxAge: 5 * 60 },
  "__Host-rcat_google_pkce": { httpOnly: true, maxAge: 5 * 60 },
} as const;

export type HostCookieName = keyof typeof HOST_COOKIE_POLICIES;
export type HostCookie =
  | { name: HostCookieName; value: string; clear?: never }
  | { name: HostCookieName; clear: true; value?: never };

/** Serialize only opaque, scoped browser handles; never arbitrary credentials,
 * provider tokens, cookie names, lifetimes or attributes. Browser-visible CSRF
 * tokens are deliberately not HttpOnly; all other handles are HttpOnly.
 */
export function encodeHostCookies(cookies: readonly HostCookie[]): string[] {
  const seen = new Set<HostCookieName>();
  return cookies.map((cookie) => {
    const name = cookie.name;
    if (!Object.hasOwn(HOST_COOKIE_POLICIES, name) || seen.has(name)) {
      throw new Error("Invalid or duplicate host cookie");
    }
    seen.add(name);
    const policy = HOST_COOKIE_POLICIES[name];
    const clearing = cookie.clear === true;
    if (clearing && cookie.value !== undefined) {
      throw new Error("Invalid clear-cookie operation");
    }
    const value = clearing ? "" : cookie.value;
    if (!clearing) {
      if (typeof value !== "string") throw new Error("Invalid cookie handle");
      digestOpaqueSecret(value);
    }
    return [
      `${name}=${encodeURIComponent(value ?? "")}`,
      ...(policy.httpOnly ? ["HttpOnly"] : []),
      "Secure",
      "SameSite=Lax",
      "Path=/",
      `Max-Age=${clearing ? 0 : policy.maxAge}`,
    ].join("; ");
  });
}

export function createSessionCookie(secret: string): string {
  return encodeHostCookies([{ name: SESSION_COOKIE, value: secret }])[0]!;
}

export function clearSessionCookie(): string {
  return encodeHostCookies([{ name: SESSION_COOKIE, clear: true }])[0]!;
}
