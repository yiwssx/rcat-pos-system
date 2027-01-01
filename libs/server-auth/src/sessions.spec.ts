import { describe, expect, it } from "vitest";
import {
  clearSessionCookie,
  constantTimeDigestMatch,
  createSessionCookie,
  digestOpaqueSecret,
  encodeHostCookies,
  newOpaqueSecret,
} from "./sessions";

describe("server-only session and CSRF primitives", () => {
  it("generates unpredictable 256-bit secrets and stores only digests", () => {
    const one = newOpaqueSecret();
    const two = newOpaqueSecret();
    expect(one).toHaveLength(43);
    expect(two).not.toBe(one);
    const digest = digestOpaqueSecret(one);
    expect(digest).toHaveLength(32);
    expect(digest.toString("base64url")).not.toBe(one);
    expect(constantTimeDigestMatch(digest, one)).toBe(true);
    expect(constantTimeDigestMatch(digest, two)).toBe(false);
    expect(constantTimeDigestMatch(digest, "malformed")).toBe(false);
  });

  it("sets secure host-only cookies and supports logout", () => {
    const secret = newOpaqueSecret();
    const cookie = createSessionCookie(secret);
    expect(cookie).toContain("__Host-rcat_session=");
    expect(cookie).toContain("HttpOnly");
    expect(cookie).toContain("Secure");
    expect(cookie).toContain("SameSite=Lax");
    expect(cookie).toContain("Path=/");
    expect(cookie).not.toContain("Domain=");
    expect(clearSessionCookie()).toContain("Max-Age=0");
  });

  it("serializes only fixed opaque handles with immutable cookie attributes", () => {
    const opaque = newOpaqueSecret();
    const headers = encodeHostCookies([
      { name: "__Host-rcat_session", value: opaque },
      { name: "__Host-rcat_csrf", value: opaque },
      { name: "__Host-rcat_google_state", value: opaque },
      { name: "__Host-rcat_google_nonce", clear: true },
      { name: "__Host-rcat_google_pkce", clear: true },
    ]);
    expect(headers).toEqual([
      `__Host-rcat_session=${opaque}; HttpOnly; Secure; SameSite=Lax; Path=/; Max-Age=43200`,
      `__Host-rcat_csrf=${opaque}; Secure; SameSite=Lax; Path=/; Max-Age=43200`,
      `__Host-rcat_google_state=${opaque}; HttpOnly; Secure; SameSite=Lax; Path=/; Max-Age=300`,
      "__Host-rcat_google_nonce=; HttpOnly; Secure; SameSite=Lax; Path=/; Max-Age=0",
      "__Host-rcat_google_pkce=; HttpOnly; Secure; SameSite=Lax; Path=/; Max-Age=0",
    ]);
    expect(() =>
      encodeHostCookies([
        { name: "__Host-rcat_google_state", value: "invalid" },
      ]),
    ).toThrow();
    expect(() =>
      encodeHostCookies([
        { name: "__Host-rcat_session", value: opaque },
        { name: "__Host-rcat_session", clear: true },
      ]),
    ).toThrow();
  });
});
