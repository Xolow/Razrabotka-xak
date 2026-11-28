"use client";
import { registrationStatus } from "@/components/status";
import { SelectField } from "@/components/select-field";
import { useState } from "react";
import * as api from "@/api/registrations";
import type { History } from "@/types";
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

export default function Registrations() {
  const [status, S] = useState(""),
    [offset, O] = useState(0),
    [history, H] = useState<History[] | null>(null),
    [error, E] = useState("");
  const data = useLoad(() => api.list(status, offset), [status, offset]);
  async function show(id: string) {
    try {
      E("");
      H(await api.history(id));
    } catch (e) {
      E(message(e));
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
          rows={(data.data?.items || []).map((r) => [
            r.student_id,
            r.event_id,
            registrationStatus(r.status),
            <button onClick={() => show(r.id)}>История</button>,
          ])}
        />
        <Pager offset={offset} total={data.data?.total || 0} onChange={O} />
      </State>
      <ErrorText value={error} />
      {history && (
        <section>
          <h2>История изменений</h2>
          <Table
            headers={["Было", "Стало", "Дата", "Источник"]}
            rows={history.map((h) => [
              h.previous_status ? registrationStatus(h.previous_status) : "—",
              registrationStatus(h.new_status),
              h.changed_at || "—",
              h.actor,
            ])}
          />
        </section>
      )}
    </>
  );
}
