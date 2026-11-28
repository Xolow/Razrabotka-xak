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
  return digits.length > 2
    ? `${digits.slice(0, 2)}:${digits.slice(2)}`
    : digits;
}

const empty = {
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
    [error, E] = useState(""),
    [busy, B] = useState(false);
  const data = useLoad(() => api.list(q, offset), [q, offset]);
  function edit(s: Event) {
    const [date, time] = localDate(s.event_datetime).split("T");
    S(s.id);
    F({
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
    if (busy) return;
    E("");
    if (
      !form.title.trim() ||
      !form.location.trim() ||
      !form.organizer.trim() ||
      !form.event_date ||
      !/^(?:[01][0-9]|2[0-3]):[0-5][0-9]$/.test(form.event_time) ||
      !Number.isInteger(form.capacity) ||
      form.capacity < 1
    ) {
      E("Заполните обязательные поля корректно.");
      return;
    }
    B(true);
    try {
      const { event_date, event_time, ...fields } = form;
      const payload = {
        ...fields,
        title: fields.title.trim(),
        location: fields.location.trim(),
        organizer: fields.organizer.trim(),
        event_datetime: new Date(`${event_date}T${event_time}`).toISOString(),
      };
      await api.save(payload, editing);
      S(undefined);
      F(empty);
      data.reload();
    } catch (e) {
      E(message(e));
    } finally {
      B(false);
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
            "Идентификатор",
            "Название",
            "Дата",
            "Место",
            "Вместимость",
            "Занято",
            "Свободно",
            "",
          ]}
          rows={(data.data?.items || []).map((s) => [
            s.external_id || s.id,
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
                onChange={(date) =>
                  F((current) => ({ ...current, event_date: date }))
                }
                required
              />
            );
          }

          const isTime = k === "event_time";
          return (
            <label key={k}>
              {label}{" "}
              <input
                type={type}
                inputMode={isTime ? "numeric" : undefined}
                placeholder={isTime ? "ЧЧ:ММ" : undefined}
                pattern={isTime ? "(?:[01][0-9]|2[0-3]):[0-5][0-9]" : undefined}
                title={isTime ? "Введите время в формате ЧЧ:ММ" : undefined}
                min={type === "number" ? 1 : undefined}
                required
                value={form[k]}
                onChange={(event) => {
                  const value = event.target.value;
                  F((current) => ({
                    ...current,
                    [k]:
                      type === "number"
                        ? Number(value)
                        : isTime
                          ? formatTime(value)
                          : value,
                  }));
                }}
              />
            </label>
          );
        })}
        <ErrorText value={error} />
        <button disabled={busy}>Сохранить</button>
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
