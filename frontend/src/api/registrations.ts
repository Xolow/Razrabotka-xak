import { request, json, query } from "./client";
import type { Registration, Page, History } from "@/types";
export const list = (status = "", offset = 0) =>
  request<Page<Registration>>(
    "/registrations" + query({ status, limit: 50, offset }),
  );
export const create = (student_id: string, event_id: string) =>
  request<Registration>("/registrations", {
    method: "POST",
    body: json({ student_id, event_id }),
  });
export const action = (id: string, action: "cancel" | "attend") =>
  request<Registration>(`/registrations/${id}/${action}`, { method: "POST" });
export const history = (id: string) =>
  request<History[]>(`/registrations/${id}/history`);
