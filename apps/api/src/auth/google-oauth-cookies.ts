import {
  encodeHostCookies,
  type HostCookie,
} from "../../../../libs/server-auth/src";

export const GOOGLE_STATE_COOKIE = "__Host-rcat_google_state";
export const GOOGLE_NONCE_COOKIE = "__Host-rcat_google_nonce";
export const GOOGLE_VERIFIER_COOKIE = "__Host-rcat_google_pkce";

export function googleOauthCookieValues(
  state: string,
  nonce: string,
  verifier: string,
): HostCookie[] {
  return [
    { name: GOOGLE_STATE_COOKIE, value: state },
    { name: GOOGLE_NONCE_COOKIE, value: nonce },
    { name: GOOGLE_VERIFIER_COOKIE, value: verifier },
  ];
}

export function clearGoogleOauthCookieValues(): HostCookie[] {
  return [
    { name: GOOGLE_STATE_COOKIE, clear: true },
    { name: GOOGLE_NONCE_COOKIE, clear: true },
    { name: GOOGLE_VERIFIER_COOKIE, clear: true },
  ];
}

export function googleOauthCookies(
  state: string,
  nonce: string,
  verifier: string,
): string[] {
  return encodeHostCookies(googleOauthCookieValues(state, nonce, verifier));
}

export function clearGoogleOauthCookies(): string[] {
  return encodeHostCookies(clearGoogleOauthCookieValues());
}
