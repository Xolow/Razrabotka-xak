import { request, query, download } from "./client";
import type { ImportJob, Page, ImportError, ImportPreview } from "@/types";
export const list = (offset = 0) =>
  request<Page<ImportJob>>("/imports" + query({ limit: 50, offset }));
export const get = (id: string) => request<ImportJob>(`/imports/${id}`);
export const errors = (id: string, offset = 0) =>
  request<Page<ImportError>>(
    `/imports/${id}/errors` + query({ limit: 50, offset }),
  );
export const upload = (file: File, file_type: string, preview = false) => {
  const body = new FormData();
  body.set("file", file);
  body.set("file_type", file_type);
  return request<ImportJob | ImportPreview>(
    `/imports${preview ? "/preview" : ""}`,
    {
      method: "POST",
      body,
    },
  );
};
export const exportErrors = (id: string) =>
  download(`/imports/${id}/export-errors`, "ошибки-импорта.xlsx");
