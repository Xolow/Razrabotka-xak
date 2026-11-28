import { request, query, download } from "./client";
import type { Dashboard, Report, Page } from "@/types";
export const dashboard = () => request<Dashboard>("/analytics/dashboard");
export const events = (offset = 0, as_of = "") =>
  request<Page<Report>>(
    "/analytics/events" + query({ limit: 50, offset, as_of }),
  );
export const event = (id: string, as_of = "") =>
  request<Report>(`/analytics/events/${id}` + query({ as_of }));
export const attendance = (as_of = "", offset = 0) =>
  request<Page<Report>>(
    "/analytics/attendance" + query({ as_of, limit: 50, offset }),
  );
export const exportReport = (event_id = "", as_of = "") =>
  download("/analytics/export" + query({ event_id, as_of }), "отчет.xlsx");
