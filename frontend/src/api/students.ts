import { request, json, query } from "./client";
import type { Student, Page } from "@/types";
export const list = (q = "", group_name = "", offset = 0) =>
  request<Page<Student>>(
    "/students" + query({ q, group_name, limit: 50, offset }),
  );
export const save = (data: Partial<Student>, id?: string) =>
  request<Student>(`/students${id ? `/${id}` : ""}`, {
    method: id ? "PATCH" : "POST",
    body: json(data),
  });
export const get = (id: string) => request<Student>(`/students/${id}`);

export const remove = (id: string) =>
  request<void>(`/students/${id}`, { method: "DELETE" });
