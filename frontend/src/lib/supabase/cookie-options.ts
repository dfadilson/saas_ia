// The Supabase auth cookies must survive closing the browser and restarting the computer.
// An explicit Max-Age (400 days, the maximum browsers honor) makes them persistent cookies, not session cookies.
// Refresh tokens keep renewing the session while it is used; the same options are used by the browser client,
// the server client and proxy.ts so every place that writes the cookie writes it the same way.
export const AUTH_COOKIE_OPTIONS = {
  path: "/",
  sameSite: "lax" as const,
  maxAge: 60 * 60 * 24 * 400,
};
