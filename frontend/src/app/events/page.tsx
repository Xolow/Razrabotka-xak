"use client";
import Link from "next/link";
import { useState, type FormEvent } from "react";
import * as api from "@/api/events";
import type { Event } from "@/types";
import { DateField } from "@/components/date-field";
import {
  useLoad,
  State,
  Pager,
  Table,
  ErrorText,
  message,
} from "@/components/common";
function localDate(value: string) {
  const date = new Date(value);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000)
    .toISOString()
    .slice(0, 16);
}
function formatTime(value: string) {
  const digits = value.replace(/\D/g, "").slice(0, 4);
  return digits.length > 2 ? `${digits.slice(0, 2)}:${digits.slice(2)}` : digits;
}

const empty = {
  external_id: "",
  title: "",
  event_date: "",
  event_time: "",
  location: "",
  capacity: 1,
  organizer: "",
};
export default function Events() {
  const [q, Q] = useState(""),
    [offset, O] = useState(0),
    [editing, S] = useState<string | undefined>(),
    [form, F] = useState(empty),
    [error, E] = useState("");
  const data = useLoad(() => api.list(q, offset), [q, offset]);
  function edit(s: Event) {
    const [date, time] = localDate(s.event_datetime).split("T");
    S(s.id);
    F({
      external_id: s.external_id || "",
      title: s.title,
      event_date: date,
      event_time: time,
      location: s.location,
      capacity: s.capacity,
      organizer: s.organizer,
    });
  }
  async function submit(e: FormEvent) {
    e.preventDefault();
    E("");
    try {
      const { external_id, event_date, event_time, ...fields } = form;
      const payload = {
        ...fields,
        event_datetime: new Date(`${event_date}T${event_time}`).toISOString(),
      };
      await api.save(
        editing ? payload : { ...payload, external_id: external_id || null },
        editing,
      );
      S(undefined);
      F(empty);
      data.reload();
    } catch (e) {
      E(message(e));
    }
  }
  return (
    <>
      <h1>Мероприятия</h1>
      <label>
        Поиск{" "}
        <input
          value={q}
          onChange={(e) => {
            Q(e.target.value);
            O(0);
          }}
        />
      </label>
      <State {...data}>
        <Table
          headers={[
            "Название",
            "Дата",
            "Место",
            "Вместимость",
            "Занято",
            "Свободно",
            "",
          ]}
          rows={(data.data?.items || []).map((s) => [
            <Link href={`/events/${s.id}`}>{s.title}</Link>,
            s.event_datetime,
            s.location,
            s.capacity,
            s.occupied_places,
            s.available_places,
            <button onClick={() => edit(s)}>Редактировать</button>,
          ])}
        />
        <Pager offset={offset} total={data.data?.total || 0} onChange={O} />
      </State>
      <h2>{editing ? "Редактировать мероприятие" : "Создать мероприятие"}</h2>
      <form onSubmit={submit}>
        {(
          [
            ["external_id", "Идентификатор", "text"],
            ["title", "Название", "text"],
            ["event_date", "Дата", "date"],
            ["event_time", "Время", "text"],
            ["location", "Место", "text"],
            ["capacity", "Вместимость", "number"],
            ["organizer", "Организатор", "text"],
          ] as const
        ).map(([k, label, type]) => {
          if (k === "event_date") {
            return (
              <DateField
                key={k}
                label={label}
                value={form.event_date}
                onChange={(date) => F((current) => ({ ...current, event_date: date }))}
                required
              />
            );
          }

          const isTime = k === "event_time";
          return (
            <label key={k}>
              {label}{" "}
              <input
                disabled={Boolean(editing) && k === "external_id"}
                type={type}
                inputMode={isTime ? "numeric" : undefined}
                placeholder={isTime ? "ЧЧ:ММ" : undefined}
                pattern={isTime ? "(?:[01][0-9]|2[0-3]):[0-5][0-9]" : undefined}
                title={isTime ? "Введите время в формате ЧЧ:ММ" : undefined}
                min={type === "number" ? 1 : undefined}
                required={k !== "external_id"}
                value={form[k]}
                onChange={(event) => {
                  const value = event.target.value;
                  F((current) => ({
                    ...current,
                    [k]: type === "number" ? Number(value) : isTime ? formatTime(value) : value,
                  }));
                }}
              />
            </label>
          );
        })}
        <ErrorText value={error} />
        <button>Сохранить</button>
        {editing && (
          <button
            type="button"
            onClick={() => {
              S(undefined);
              F(empty);
            }}
          >
            Отмена
          </button>
        )}
      </form>
    </>
  );
}
