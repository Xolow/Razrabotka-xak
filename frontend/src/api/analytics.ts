import { request, query, download } from "./client";
import type { Dashboard, Report, Page } from "@/types";
export const dashboard = () => request<Dashboard>("/analytics/dashboard");

async function listReports(kind: "events" | "attendance", as_of: string) {
  const reports = new Map<string, Report>();
  let offset = 0;
  while (true) {
    const page = await request<Page<Report>>(
      "/analytics/" + kind + query({ limit: 200, offset, as_of }),
    );
    for (const report of page.items) reports.set(report.id, report);
    offset += page.items.length;
    if (!page.items.length || offset >= page.total) return Array.from(reports.values());
  }
}

export const events = (as_of = "") => listReports("events", as_of);
export const event = (id: string, as_of = "") =>
  request<Report>(`/analytics/events/${id}` + query({ as_of }));
export const attendance = (as_of = "") => listReports("attendance", as_of);
export const exportReport = (event_id = "", as_of = "") =>
  download("/analytics/export" + query({ event_id, as_of }), "отчет.xlsx");
