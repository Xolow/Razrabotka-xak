import { request, json } from "./client";
export const login = (username: string, password: string) =>
  request<{ access_token: string }>("/auth/login", {
    method: "POST",
    body: json({ username, password }),
  });
export const logout = () => request<void>("/auth/logout", { method: "POST" });
export const me = () =>
  request<{ id: string; username: string; role: string }>("/auth/me");
