"use client";
import { useState, type FormEvent } from "react";
import * as api from "@/api/students";
import type { Student } from "@/types";
import {
  useLoad,
  State,
  Pager,
  Table,
  ErrorText,
  message,
} from "@/components/common";
const empty = { external_id: "", full_name: "", group_name: "", contact: "" };
export default function Students() {
  const [q, Q] = useState(""),
    [group, G] = useState(""),
    [offset, O] = useState(0),
    [editing, S] = useState<string | undefined>(),
    [form, F] = useState(empty),
    [error, E] = useState("");
  const data = useLoad(() => api.list(q, group, offset), [q, group, offset]);
  function edit(s: Student) {
    S(s.id);
    F({
      external_id: s.external_id || "",
      full_name: s.full_name,
      group_name: s.group_name,
      contact: s.contact,
    });
  }
  async function submit(e: FormEvent) {
    e.preventDefault();
    E("");
    try {
      await api.save(
        editing
          ? {
              full_name: form.full_name,
              group_name: form.group_name,
              contact: form.contact,
            }
          : { ...form, external_id: form.external_id || null },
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
      <h1>Студенты</h1>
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
      <label>
        Группа{" "}
        <input
          value={group}
          onChange={(e) => {
            G(e.target.value);
            O(0);
          }}
        />
      </label>
      <State {...data}>
        <Table
          headers={["Идентификатор", "ФИО", "Группа", "Контакт", ""]}
          rows={(data.data?.items || []).map((s) => [
            s.external_id,
            s.full_name,
            s.group_name,
            s.contact,
            <button onClick={() => edit(s)}>Редактировать</button>,
          ])}
        />
        <Pager offset={offset} total={data.data?.total || 0} onChange={O} />
      </State>
      <h2>{editing ? "Редактировать студента" : "Создать студента"}</h2>
      <form onSubmit={submit}>
        {(
          [
            ["external_id", "Идентификатор"],
            ["full_name", "ФИО"],
            ["group_name", "Группа"],
            ["contact", "Контакт"],
          ] as const
        ).map(([k, label]) => (
          <label key={k}>
            {label}{" "}
            <input
              disabled={Boolean(editing) && k === "external_id"}
              required={k !== "external_id"}
              value={form[k]}
              onChange={(e) => F({ ...form, [k]: e.target.value })}
            />
          </label>
        ))}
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
