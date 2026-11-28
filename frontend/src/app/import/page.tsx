"use client";
import { useState, useEffect, useRef, type FormEvent } from "react";
import * as api from "@/api/imports";
import type { ImportJob, ImportPreview } from "@/types";
import { SelectField } from "@/components/select-field";
import {
  importStatus,
  importType,
  registrationStatus,
} from "@/components/status";
import {
  useLoad,
  State,
  Pager,
  Table,
  ErrorText,
  message,
} from "@/components/common";
const fileTypes = [
  { value: "students", label: "Студенты" },
  { value: "events", label: "Мероприятия" },
  { value: "registrations", label: "Заявки" },
];

const fieldLabels: Record<string, string> = {
  external_id: "Идентификатор",
  full_name: "ФИО",
  group_name: "Группа",
  contact: "Контакт",
  title: "Название",
  event_datetime: "Дата и время",
  location: "Место",
  capacity: "Вместимость",
  organizer: "Организатор",
  student_external_id: "Идентификатор студента",
  event_external_id: "Идентификатор мероприятия",
  status: "Статус",
  registered_at: "Дата регистрации",
  cancelled_at: "Дата отмены",
  attended_at: "Дата посещения",
};
export default function Import() {
  const [file, F] = useState<File | null>(null),
    [kind, K] = useState("students"),
    [offset, O] = useState(0),
    [selected, S] = useState<ImportJob | null>(null),
    [errorOffset, EO] = useState(0),
    [preview, P] = useState<ImportPreview | null>(null),
    [error, E] = useState(""),
    [busy, B] = useState(false),
    [resultLoading, RL] = useState(false),
    [resultError, RE] = useState("");
  const dialog = useRef<HTMLDialogElement>(null);
  const uploadButton = useRef<HTMLButtonElement>(null);
  const returnFocus = useRef<HTMLElement | null>(null);
  const request = useRef(0);
  const jobs = useLoad(() => api.list(offset), [offset]);
  function openResult(trigger: HTMLElement | null) {
    returnFocus.current = trigger;
    RE("");
    if (!dialog.current?.open) dialog.current?.showModal();
  }
  async function showResult(id: string, trigger: HTMLElement) {
    const sequence = ++request.current;
    S(null);
    EO(0);
    RL(true);
    openResult(trigger);
    try {
      const job = await api.get(id);
      if (request.current === sequence) S(job);
    } catch (e) {
      if (request.current === sequence) RE(message(e));
    } finally {
      if (request.current === sequence) RL(false);
    }
  }
  const errors = useLoad(
    () =>
      selected ? api.errors(selected.id, errorOffset) : Promise.resolve(null),
    [selected?.id, selected?.status, errorOffset],
  );
  useEffect(() => {
    if (!selected || !["pending", "running"].includes(selected.status)) return;
    let active = true;
    let inFlight = false;
    const sequence = request.current;
    const timer = setInterval(() => {
      if (inFlight) return;
      inFlight = true;
      api.get(selected.id)
        .then((job) => {
          if (!active || request.current !== sequence) return;
          S(job);
          jobs.reload();
        })
        .catch((e) => {
          if (active && request.current === sequence) RE(message(e));
        })
        .finally(() => {
          inFlight = false;
        });
    }, 3000);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [selected?.id, selected?.status]);
  async function act(fn: () => Promise<unknown>) {
    if (busy) return;
    B(true);
    try {
      E("");
      await fn();
    } catch (e) {
      E(message(e));
    } finally {
      B(false);
    }
  }
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!file || !/\.xlsx$/i.test(file.name)) {
      E("Выберите файл .xlsx.");
      return;
    }
    if (file)
      await act(async () => {
        const j = (await api.upload(file, kind)) as ImportJob;
        ++request.current;
        S(j);
        EO(0);
        RL(false);
        openResult(uploadButton.current);
        jobs.reload();
      });
  }
  return (
    <>
      <h1>Импорт Excel</h1>
      <form onSubmit={submit}>
        <SelectField
          label="Тип файла"
          value={kind}
          options={fileTypes}
          onChange={K}
        />
        <label>
          Файл Excel{" "}
          <input
            type="file"
            accept=".xlsx"
            required
            onChange={(e) => F(e.target.files?.[0] || null)}
          />
        </label>
        <button
          type="button"
          disabled={!file || busy}
          onClick={() => {
            if (!file || !/\.xlsx$/i.test(file.name)) {
              E("Выберите файл .xlsx.");
              return;
            }
            void act(async () =>
              P((await api.upload(file, kind, true)) as ImportPreview),
            );
          }}
        >
          Предварительный просмотр
        </button>
        <button ref={uploadButton} disabled={busy}>Импортировать</button>
      </form>
      <ErrorText value={error} />
      {preview != null && (
        <section>
          <h2>Предварительный просмотр</h2>
          <p>
            Всего строк: {preview.total_rows}; корректных: {preview.valid_rows};
            дубликатов: {preview.duplicate_rows}; ошибок: {preview.error_count}.
          </p>
          <Table
            headers={["Строка", "Идентификатор", "Состояние", "Данные"]}
            rows={preview.rows.map((row) => [
              row.row_number,
              row.external_id || "—",
              importStatus(row.status),
              Object.entries(row.values || {})
                .map(
                  ([key, value]) =>
                    `${fieldLabels[key] || key}: ${key === "status" ? registrationStatus(String(value).toUpperCase()) : value}`,
                )
                .join("; "),
            ])}
          />
          <Table
            headers={["Строка", "Код", "Описание"]}
            rows={preview.errors.map((row) => [
              row.row_number,
              row.code,
              row.message,
            ])}
          />
        </section>
      )}
      <h2>История импорта</h2>
      <State {...jobs} loading={jobs.loading && !jobs.data}>
        <Table
          headers={["Файл", "Тип", "Состояние", "Обработано", "Ошибки", ""]}
          rows={(jobs.data?.items || []).map((j) => [
            j.filename,
            importType(j.file_type),
            importStatus(j.status),
            `${j.processed_rows ?? 0} / ${j.total_rows ?? 0}`,
            j.error_count ?? 0,
            <button
              disabled={busy}
              onClick={(event) => void showResult(j.id, event.currentTarget)}
            >
              Результат
            </button>,
          ])}
        />
        <Pager offset={offset} total={jobs.data?.total || 0} onChange={O} />
      </State>
      <dialog
        ref={dialog}
        className="workspace-dialog workspace-dialog--wide"
        aria-labelledby="import-result-title"
        onClose={() => {
          ++request.current;
          S(null);
          RL(false);
          RE("");
          const trigger = returnFocus.current;
          (trigger?.isConnected ? trigger : uploadButton.current)?.focus();
        }}
      >
        <h2 id="import-result-title">Результат импорта</h2>
        <button type="button" onClick={() => dialog.current?.close()}>
          Закрыть
        </button>
        {resultLoading && <p role="status">Загрузка…</p>}
        <ErrorText value={resultError} />
        {selected && (
          <section>
            <p>
              Файл: {selected.filename}; тип: {importType(selected.file_type)};
              состояние: {importStatus(selected.status)}.
            </p>
            <p>
              Обработано: {selected.processed_rows ?? 0} /{" "}
              {selected.total_rows ?? 0}; импортировано:{" "}
              {selected.imported_rows ?? 0}; дубликатов:{" "}
              {selected.duplicate_rows ?? 0}; ошибок: {selected.error_count ?? 0}.
            </p>
            {selected.failure_reason && (
              <p role="alert">{selected.failure_reason}</p>
            )}
            <h3>Ошибки</h3>
            <State {...errors}>
              <Table
                headers={[
                  "Строка",
                  "Идентификатор",
                  "Код",
                  "Описание",
                  "Конфликтующая запись",
                ]}
                rows={(errors.data?.items || []).map((row) => [
                  row.row_number,
                  row.external_id || "—",
                  row.code,
                  row.message,
                  row.conflicting_external_id || "—",
                ])}
              />
              <Pager
                offset={errorOffset}
                total={errors.data?.total || 0}
                onChange={EO}
              />
            </State>
            <button type="button" onClick={() => {
              RE("");
              const sequence = request.current;
              void api.exportErrors(selected.id).catch((e) => {
                if (request.current === sequence) RE(message(e));
              });
            }}>
              Скачать ошибки Excel
            </button>
          </section>
        )}
      </dialog>
    </>
  );
}
