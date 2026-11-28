"use client";
import { registrationStatus } from "@/components/status";
import { SelectField } from "@/components/select-field";
import { use, useState } from "react";
import * as events from "@/api/events";
import * as students from "@/api/students";
import * as regs from "@/api/registrations";
import {
  useLoad,
  State,
  Pager,
  Table,
  ErrorText,
  message,
} from "@/components/common";
export default function EventPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = use(params);
  const [offset, O] = useState(0),
    [q, Q] = useState(""),
    [student, S] = useState(""),
    [error, E] = useState("");
  const event = useLoad(() => events.get(id), [id]),
    participants = useLoad(() => events.participants(id, offset), [id, offset]),
    people = useLoad(() => students.list(q), [q]),
    labels = useLoad(
      async () =>
        Object.fromEntries(
          await Promise.all(
            (participants.data?.items || []).map(async (r) => [
              r.student_id,
              (await students.get(r.student_id)).full_name,
            ]),
          ),
        ),
      [participants.data],
    );
  async function perform(fn: () => Promise<unknown>) {
    E("");
    try {
      await fn();
      event.reload();
      participants.reload();
    } catch (e) {
      E(message(e));
    }
  }
  return (
    <>
      <State {...event}>
        {event.data && (
          <>
            <h1>{event.data.title}</h1>
            <p>
              {event.data.event_datetime} · {event.data.location}
            </p>
            <p>
              Вместимость: {event.data.capacity}; занято:{" "}
              {event.data.occupied_places}; свободно:{" "}
              {event.data.available_places}
            </p>
          </>
        )}
      </State>
      <h2>Регистрация студента</h2>
      <label>
        Поиск студента{" "}
        <input
          value={q}
          onChange={(e) => {
            Q(e.target.value);
            S("");
          }}
        />
      </label>
      <State {...people}>
        <SelectField
          label="Студент"
          value={student}
          options={[
            { value: "", label: "Выберите студента" },
            ...(people.data?.items ?? []).map((entry) => ({
              value: entry.id,
              label: `${entry.full_name} (${entry.group_name}, ${entry.external_id || entry.id})`,
            })),
          ]}
          onChange={S}
        />
        <button
          disabled={!student}
          onClick={() => perform(() => regs.create(student, id))}
        >
          Зарегистрировать
        </button>
      </State>
      <ErrorText value={error} />
      <h2>Участники</h2>
      <State {...participants}>
        <Table
          headers={["Студент", "Статус", "Действия"]}
          rows={(participants.data?.items || []).map((r) => [
            labels.data?.[r.student_id] || r.student_id,
            registrationStatus(r.status),
            <>
              <button
                disabled={r.status !== "REGISTERED"}
                onClick={() => perform(() => regs.action(r.id, "cancel"))}
              >
                Отменить регистрацию
              </button>
              <button
                disabled={r.status !== "REGISTERED"}
                onClick={() => perform(() => regs.action(r.id, "attend"))}
              >
                Отметить посещение
              </button>
            </>,
          ])}
        />
        <Pager
          offset={offset}
          total={participants.data?.total || 0}
          onChange={O}
        />
      </State>
    </>
  );
}
