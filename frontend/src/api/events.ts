import { request, json, query } from "./client";
import type { Event, Page, Registration } from "@/types";
export const list = (q = "", offset = 0) =>
  request<Page<Event>>("/events" + query({ q, limit: 50, offset }));
export const get = (id: string) => request<Event>(`/events/${id}`);
export const participants = (id: string, offset = 0) =>
  request<Page<Registration>>(
    `/events/${id}/participants` + query({ limit: 50, offset }),
  );
export const save = (data: Partial<Event>, id?: string) =>
  request<Event>(`/events${id ? `/${id}` : ""}`, {
    method: id ? "PATCH" : "POST",
    body: json(data),
  });
