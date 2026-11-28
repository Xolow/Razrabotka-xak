"use client";
import { registrationStatus } from "@/components/status";
import { SelectField } from "@/components/select-field";
import { useEffect, useRef, useState } from "react";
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
    [selectionVersion, SV] = useState(0),
    [historyLoading, HL] = useState(false),
    [error, E] = useState("");
  const historyRequest = useRef(0);
  const historyHeading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (selectionVersion) historyHeading.current?.focus();
  }, [selectionVersion]);
  const data = useLoad(() => api.list(status, offset), [status, offset]);
  async function show(id: string, label: string) {
    const requestId = ++historyRequest.current;
    HS(label);
    SV((version) => version + 1);
    HL(true);
    H(null);
    E("");
    try {
      const result = await api.history(id);
      if (requestId === historyRequest.current) H(result);
    } catch (e) {
      if (requestId === historyRequest.current) E(message(e));
    } finally {
      if (requestId === historyRequest.current) HL(false);
    }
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
                onClick={() => show(registration.id, `${student} — ${event}`)}
              >
                История
              </button>,
            ];
          })}
        />
        <Pager offset={offset} total={data.data?.total || 0} onChange={O} />
      </State>
      {historySelected && (
        <section aria-labelledby="history-heading">
          <h2 id="history-heading" ref={historyHeading} tabIndex={-1}>
            История изменений
          </h2>
          <p>{historySelected}</p>
          <ErrorText value={error} />
          {historyLoading && <p>Загрузка истории…</p>}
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
        </section>
      )}
    </>
  );
}
