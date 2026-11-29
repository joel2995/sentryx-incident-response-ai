// Server-only helpers shared by the auth route handlers and the API proxy.
export const SESSION_COOKIE = "ikb_session";
export const API_URL = (process.env.API_URL ?? "http://localhost:8000").replace(/\/$/, "");
