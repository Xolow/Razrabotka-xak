export class ApiError extends Error {
  constructor(
    message: string,
    public code?: string,
    public details?: unknown,
    public requestId?: string,
  ) {
    super(message);
  }
}
export function token() {
  return typeof window === "undefined" ? null : sessionStorage.getItem("token");
}
export async function request<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const headers = new Headers(init.headers);
  const t = token();
  if (t) headers.set("Authorization", `Bearer ${t}`);
  if (init.body && !(init.body instanceof FormData))
    headers.set("Content-Type", "application/json");
  let response: Response;
  try {
    response = await fetch(`/api/v1${path}`, {
      ...init,
      headers,
      cache: "no-store",
    });
  } catch {
    throw new ApiError("Не удалось связаться с сервером");
  }
  if (!response.ok) {
    let e;
    try {
      e = await response.json();
    } catch {}
    if (
      response.status === 401 &&
      typeof window !== "undefined" &&
      !path.startsWith("/auth/login")
    ) {
      sessionStorage.removeItem("token");
      window.location.assign("/login");
    }
    throw new ApiError(
      e?.error?.message || `Ошибка сервера (${response.status})`,
      e?.error?.code,
      e?.error?.details,
      e?.error?.request_id,
    );
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}
export async function download(path: string, name: string) {
  const headers = new Headers();
  const t = token();
  if (t) headers.set("Authorization", `Bearer ${t}`);
  const r = await fetch(`/api/v1${path}`, { headers });
  if (!r.ok) throw new ApiError(`Не удалось скачать файл (${r.status})`);
  const url = URL.createObjectURL(await r.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}
export const json = (value: unknown) => JSON.stringify(value);
export function query(params: Record<string, string | number | undefined>) {
  const p = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== "") p.set(k, String(v));
  });
  const s = p.toString();
  return s ? `?${s}` : "";
}
