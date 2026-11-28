"use client";
import { registrationStatus } from "@/components/status";
import { SelectField } from "@/components/select-field";
import { useRef, useState } from "react";
import * as api from "@/api/registrations";
import type { History, Registration } from "@/types";
import {
  useLoad,
  State,
  Pager,
  Table,
  ErrorText,
  message,
} from "@/components/common";
const statuses = [
  { value: "", label: "Все" },
  { value: "REGISTERED", label: "Зарегистрирован" },
  { value: "CANCELLED", label: "Отменён" },
  { value: "ATTENDED", label: "Посетил" },
];

function referenceLabels(registration: Registration) {
  const student = registration.student
    ? `${registration.student.full_name} (${registration.student.external_id || "идентификатор отсутствует"})`
    : "Студент недоступен";
  const event = registration.event
    ? `${registration.event.title} (${registration.event.external_id || "идентификатор отсутствует"})`
    : "Мероприятие недоступно";
  return { student, event };
}

export default function Registrations() {
  const [status, S] = useState(""),
    [offset, O] = useState(0),
    [history, H] = useState<History[] | null>(null),
    [historySelected, HS] = useState(""),
    [historyLoading, HL] = useState(false),
    [error, E] = useState("");
  const historyRequest = useRef(0);
  const historyDialog = useRef<HTMLDialogElement>(null);
  const historyHeading = useRef<HTMLHeadingElement>(null);
  const historyTrigger = useRef<HTMLButtonElement>(null);
  const data = useLoad(() => api.list(status, offset), [status, offset]);
  async function show(id: string, label: string, trigger: HTMLButtonElement) {
    const requestId = ++historyRequest.current;
    historyTrigger.current = trigger;
    HS(label);
    HL(true);
    H(null);
    E("");
    historyDialog.current?.showModal();
    historyHeading.current?.focus();
    try {
      const result = await api.history(id);
      if (requestId === historyRequest.current) H(result);
    } catch (e) {
      if (requestId === historyRequest.current) E(message(e));
    } finally {
      if (requestId === historyRequest.current) HL(false);
    }
  }
  function closeHistory() {
    // Invalidate in-flight work so a response from a prior opening cannot
    // populate the next student's dialog.
    ++historyRequest.current;
    HL(false);
    H(null);
    E("");
    HS("");
    historyTrigger.current?.focus();
  }
  return (
    <>
      <h1>Регистрации</h1>
      <SelectField
        label="Статус"
        value={status}
        options={statuses}
        onChange={(nextStatus) => {
          S(nextStatus);
          O(0);
        }}
      />
      <State {...data}>
        <Table
          headers={["Студент", "Мероприятие", "Статус", ""]}
          rows={(data.data?.items || []).map((registration) => {
            const { student, event } = referenceLabels(registration);
            return [
              student,
              event,
              registrationStatus(registration.status),
              <button
                onClick={(e) =>
                  show(registration.id, `${student} — ${event}`, e.currentTarget)
                }
              >
                История
              </button>,
            ];
          })}
        />
        <Pager offset={offset} total={data.data?.total || 0} onChange={O} />
      </State>
      <dialog
        ref={historyDialog}
        className="workspace-dialog workspace-dialog--wide"
        aria-labelledby="history-heading"
        onClose={closeHistory}
      >
        <section>
          <h2 id="history-heading" ref={historyHeading} tabIndex={-1}>
            История изменений
          </h2>
          <p>{historySelected}</p>
          <ErrorText value={error} />
          {historyLoading && <p role="status">Загрузка истории…</p>}
          {!historyLoading && history?.length === 0 && (
            <p>История изменений отсутствует.</p>
          )}
          {history && history.length > 0 && (
            <Table
              headers={["Было", "Стало", "Дата", "Источник", "Причина"]}
              rows={history.map((h) => [
                h.previous_status ? registrationStatus(h.previous_status) : "—",
                registrationStatus(h.new_status),
                h.changed_at || "—",
                h.actor,
                h.reason || "—",
              ])}
            />
          )}
          <div className="workspace-dialog-actions">
            <button type="button" onClick={() => historyDialog.current?.close()}>
              Закрыть
            </button>
          </div>
        </section>
      </dialog>
    </>
  );
}
