"use client";
import { registrationStatus } from "@/components/status";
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
      <label>
        Статус{" "}
        <select
          value={status}
          onChange={(e) => {
            S(e.target.value);
            O(0);
          }}
        >
          <option value="">Все</option>
          <option value="REGISTERED">Зарегистрирован</option>
          <option value="CANCELLED">Отменён</option>
          <option value="ATTENDED">Посетил</option>
        </select>
      </label>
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
