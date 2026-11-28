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
const empty = { full_name: "", group_name: "", contact: "" };
export default function Students() {
  const [q, Q] = useState(""),
    [group, G] = useState(""),
    [offset, O] = useState(0),
    [editing, S] = useState<string | undefined>(),
    [form, F] = useState(empty),
    [error, E] = useState(""),
    [busy, B] = useState(false);
  const data = useLoad(() => api.list(q, group, offset), [q, group, offset]);
  function edit(s: Student) {
    S(s.id);
    F({
      full_name: s.full_name,
      group_name: s.group_name,
      contact: s.contact,
    });
  }
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    E("");
    if (
      !form.full_name.trim() ||
      !form.group_name.trim() ||
      !form.contact.trim()
    ) {
      E("Заполните обязательные поля.");
      return;
    }
    B(true);
    try {
      await api.save(
        editing
          ? {
              full_name: form.full_name.trim(),
              group_name: form.group_name.trim(),
              contact: form.contact.trim(),
            }
          : {
              full_name: form.full_name.trim(),
              group_name: form.group_name.trim(),
              contact: form.contact.trim(),
            },
        editing,
      );
      S(undefined);
      F(empty);
      data.reload();
    } catch (e) {
      E(message(e));
    } finally {
      B(false);
    }
  }
  async function remove(s: Student) {
    if (
      busy ||
      !window.confirm(
        "Удалить из активного списка? История регистраций сохранится.",
      )
    )
      return;
    B(true);
    E("");
    try {
      await api.remove(s.id);
      if (editing === s.id) {
        S(undefined);
        F(empty);
      }
      data.reload();
    } catch (e) {
      E(message(e));
    } finally {
      B(false);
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
            s.external_id || s.id,
            s.full_name,
            s.group_name,
            s.contact,
            <>
              <button disabled={busy} onClick={() => edit(s)}>
                Редактировать
              </button>{" "}
              <button disabled={busy} onClick={() => remove(s)}>
                Удалить
              </button>
            </>,
          ])}
        />
        <Pager offset={offset} total={data.data?.total || 0} onChange={O} />
      </State>
      <h2>{editing ? "Редактировать студента" : "Создать студента"}</h2>
      <form onSubmit={submit}>
        {(
          [
            ["full_name", "ФИО"],
            ["group_name", "Группа"],
            ["contact", "Контакт"],
          ] as const
        ).map(([k, label]) => (
          <label key={k}>
            {label}{" "}
            <input
              required
              value={form[k]}
              onChange={(e) => F({ ...form, [k]: e.target.value })}
            />
          </label>
        ))}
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
