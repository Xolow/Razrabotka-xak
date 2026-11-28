"use client";
import { useEffect, useRef, useState, type FormEvent } from "react";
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
type StudentForm = typeof empty;
const studentFields = [
  ["full_name", "ФИО"],
  ["group_name", "Группа"],
  ["contact", "Контакт"],
] as const;

function studentForm(student: Student): StudentForm {
  return {
    full_name: student.full_name,
    group_name: student.group_name,
    contact: student.contact,
  };
}

function payload(form: StudentForm) {
  const fields = {
    full_name: form.full_name.trim(),
    group_name: form.group_name.trim(),
    contact: form.contact.trim(),
  };
  if (fields.full_name && fields.group_name && fields.contact) return fields;
}

export default function Students() {
  const [q, Q] = useState(""),
    [group, G] = useState(""),
    [offset, O] = useState(0),
    [editing, S] = useState<Student | null>(null),
    [createForm, CF] = useState<StudentForm>(empty),
    [createError, CE] = useState(""),
    [editForm, EF] = useState<StudentForm>(empty),
    [editError, EE] = useState(""),
    [busy, B] = useState(false),
    [savingEdit, SE] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const trigger = useRef<HTMLButtonElement | null>(null);
  const data = useLoad(() => api.list(q, group, offset), [q, group, offset]);

  useEffect(() => {
    if (editing && dialog.current && !dialog.current.open) {
      dialog.current.showModal();
      dialog.current.querySelector<HTMLInputElement>("input")?.focus();
    }
  }, [editing]);

  function edit(student: Student, button: HTMLButtonElement) {
    trigger.current = button;
    EF(studentForm(student));
    EE("");
    S(student);
  }

  function closeEdit() {
    if (savingEdit) return;
    dialog.current?.close();
  }

  async function submitCreate(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    const fields = payload(createForm);
    CE(fields ? "" : "Заполните обязательные поля.");
    if (!fields) return;
    B(true);
    try {
      await api.save(fields);
      CF(empty);
      data.reload();
    } catch (e) {
      CE(message(e));
    } finally {
      B(false);
    }
  }

  async function submitEdit(e: FormEvent) {
    e.preventDefault();
    if (savingEdit || !editing) return;
    const fields = payload(editForm);
    EE(fields ? "" : "Заполните обязательные поля.");
    if (!fields) return;
    SE(true);
    try {
      await api.save(fields, editing.id);
      data.reload();
      dialog.current?.close();
    } catch (e) {
      EE(message(e));
    } finally {
      SE(false);
    }
  }

  async function remove(student: Student) {
    if (
      busy ||
      !window.confirm(
        "Удалить из активного списка? История регистраций сохранится.",
      )
    )
      return;
    B(true);
    CE("");
    try {
      await api.remove(student.id);
      data.reload();
    } catch (e) {
      CE(message(e));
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
          rows={(data.data?.items || []).map((student) => [
            student.external_id || student.id,
            student.full_name,
            student.group_name,
            student.contact,
            <>
              <button
                disabled={busy || savingEdit}
                onClick={(event) => edit(student, event.currentTarget)}
              >
                Редактировать
              </button>{" "}
              <button disabled={busy || savingEdit} onClick={() => remove(student)}>
                Удалить
              </button>
            </>,
          ])}
        />
        <Pager offset={offset} total={data.data?.total || 0} onChange={O} />
      </State>

      <h2>Создать студента</h2>
      <form onSubmit={submitCreate}>
        {studentFields.map(([key, label]) => (
          <label key={key}>
            {label}{" "}
            <input
              required
              value={createForm[key]}
              onChange={(e) => CF({ ...createForm, [key]: e.target.value })}
            />
          </label>
        ))}
        <ErrorText value={createError} />
        <button disabled={busy}>Сохранить</button>
      </form>

      <dialog
        ref={dialog}
        className="workspace-dialog"
        aria-labelledby="student-edit-title"
        onCancel={(event) => {
          if (savingEdit) event.preventDefault();
        }}
        onClose={() => {
          S(null);
          trigger.current?.focus();
        }}
      >
        {editing && (
          <>
            <h2 id="student-edit-title">Редактировать студента</h2>
            <form onSubmit={submitEdit}>
              {studentFields.map(([key, label]) => (
                <label key={key}>
                  {label}{" "}
                  <input
                    required
                    value={editForm[key]}
                    onChange={(e) =>
                      EF({ ...editForm, [key]: e.target.value })
                    }
                  />
                </label>
              ))}
              <ErrorText value={editError} />
              <button disabled={savingEdit}>
                {savingEdit ? "Сохранение…" : "Сохранить"}
              </button>
              <button type="button" disabled={savingEdit} onClick={closeEdit}>
                Отмена
              </button>
            </form>
          </>
        )}
      </dialog>
    </>
  );
}
