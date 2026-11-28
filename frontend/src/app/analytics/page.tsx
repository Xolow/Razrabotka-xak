"use client";
import { registrationStatus } from "@/components/status";
import { useState } from "react";
import * as api from "@/api/analytics";
import type { Report } from "@/types";
import {
  useLoad,
  State,
  Pager,
  Table,
  ErrorText,
  message,
} from "@/components/common";
export default function Analytics() {
  const [offset, O] = useState(0),
    [asOf, A] = useState(""),
    [attendanceOffset, AO] = useState(0),
    [detail, D] = useState<Report | null>(null),
    [error, E] = useState("");
  const events = useLoad(() => api.events(offset, asOf), [offset, asOf]),
    attendance = useLoad(
      () => api.attendance(asOf, attendanceOffset),
      [asOf, attendanceOffset],
    );
  async function act(fn: () => Promise<unknown>) {
    try {
      E("");
      await fn();
    } catch (e) {
      E(message(e));
    }
  }
  function rows(items: Report[]) {
    return items.map((x) => [
      x.title,
      x.event_datetime,
      x.capacity,
      x.occupied_places,
      x.available_places,
      x.attended,
      x.cancelled,
      <button onClick={() => act(async () => D(await api.event(x.id, asOf)))}>
        Отчёт
      </button>,
    ]);
  }
  return (
    <>
      <h1>Аналитика</h1>
      <label>
        На дату{" "}
        <input
          type="date"
          value={asOf}
          onChange={(e) => {
            A(e.target.value);
            O(0);
            AO(0);
          }}
        />
      </label>
      <button onClick={() => act(() => api.exportReport("", asOf))}>
        Экспорт Excel
      </button>
      <ErrorText value={error} />
      <h2>Мероприятия</h2>
      <State {...events}>
        <Table
          headers={[
            "Название",
            "Дата",
            "Вместимость",
            "Занято",
            "Свободно",
            "Посещения",
            "Отмены",
            "",
          ]}
          rows={rows(events.data?.items || [])}
        />
        <Pager offset={offset} total={events.data?.total || 0} onChange={O} />
      </State>
      <h2>Посещаемость прошедших мероприятий</h2>
      <State {...attendance}>
        <Table
          headers={[
            "Название",
            "Дата",
            "Вместимость",
            "Занято",
            "Свободно",
            "Посещения",
            "Отмены",
            "",
          ]}
          rows={rows(attendance.data?.items || [])}
        />
        <Pager
          offset={attendanceOffset}
          total={attendance.data?.total || 0}
          onChange={AO}
        />
      </State>
      {detail && (
        <section>
          <h2>Отчёт: {detail.title}</h2>
          <p>
            Действующие регистрации: {detail.active_registrations}; посещения:{" "}
            {detail.attended}; отмены: {detail.cancelled}; неподтверждённая
            посещаемость: {detail.unconfirmed_attendance ?? "—"}
          </p>
          <p>
            Заполненность: {detail.occupancy_rate}; посещаемость:{" "}
            {detail.attendance_rate ?? "—"}
          </p>
          <button onClick={() => act(() => api.exportReport(detail.id, asOf))}>
            Экспорт мероприятия Excel
          </button>
          <h3>Участники</h3>
          <Table
            headers={["Студент", "Группа", "Статус"]}
            rows={(detail.participants || []).map((p) => [
              p.full_name || p.student_id,
              p.group_name || "—",
              registrationStatus(p.status),
            ])}
          />
          <h3>Посещение не подтверждено</h3>
          <Table
            headers={["Студент", "Группа", "Статус"]}
            rows={(detail.unconfirmed_participants || []).map((p) => [
              p.full_name || p.student_id,
              p.group_name || "—",
              registrationStatus(p.status),
            ])}
          />
        </section>
      )}
    </>
  );
}
