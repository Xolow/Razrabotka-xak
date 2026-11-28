"use client";

import { DayPicker } from "@daypicker/react";
import { ru } from "@daypicker/react/locale/ru";
import * as Popover from "@radix-ui/react-popover";
import { useEffect, useId, useRef, useState } from "react";

const invalidDateMessage = "Введите существующую дату в формате ДД.ММ.ГГГГ.";
const calendarDateLabel = new Intl.DateTimeFormat("ru-RU", { dateStyle: "full" });

function isoDate(date: Date) {
  const year = String(date.getFullYear()).padStart(4, "0");
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function parseDate(value: string) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value) || value.startsWith("0000")) return;
  const [year, month, day] = value.split("-").map(Number);
  const date = new Date(2000, 0, 1, 12);
  date.setFullYear(year, month - 1, day);
  if (isoDate(date) === value) return date;
}

function formatDraft(raw: string) {
  const digits = raw.replace(/\D/g, "").slice(0, 8);
  return [digits.slice(0, 2), digits.slice(2, 4), digits.slice(4)]
    .filter(Boolean)
    .join(".");
}

function CalendarIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <rect x="3.5" y="5" width="17" height="15" rx="3" stroke="currentColor" strokeWidth="1.6" />
      <path d="M3.5 9.5h17M8 3.5v3M16 3.5v3" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
      <circle cx="8.5" cy="13.5" r="1" fill="currentColor" />
      <circle cx="12" cy="13.5" r="1" fill="currentColor" />
      <circle cx="15.5" cy="13.5" r="1" fill="currentColor" />
    </svg>
  );
}

type DateFieldProps = {
  label: string;
  value: string;
  onChange: (value: string) => void;
  required?: boolean;
};

export function DateField({ label, value, onChange, required }: DateFieldProps) {
  const inputId = useId();
  const errorId = `${inputId}-error`;
  const input = useRef<HTMLInputElement>(null);
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState<{ base: string; text: string } | null>(null);
  const [showError, setShowError] = useState(false);
  const invalidDraft = draft?.base === value ? draft.text : null;
  const selected = parseDate(value);
  const displayValue = invalidDraft ?? value.split("-").reverse().join(".");
  const invalid = invalidDraft !== null;

  useEffect(() => {
    input.current?.setCustomValidity(invalid ? invalidDateMessage : "");
  }, [invalid]);

  function changeText(raw: string) {
    setShowError(false);
    const text = formatDraft(raw);
    const date = parseDate(text.split(".").reverse().join("-"));

    if (!text || date) {
      setDraft(null);
      onChange(date ? isoDate(date) : "");
    } else {
      setDraft({ base: value, text });
    }
  }

  function selectDate(date: Date | undefined) {
    setDraft(null);
    setShowError(false);
    onChange(date ? isoDate(date) : "");
    setOpen(false);
  }

  return (
    <div className="date-field">
      <label htmlFor={inputId}>{label}</label>
      <Popover.Root open={open} onOpenChange={setOpen}>
        <Popover.Anchor asChild>
          <div className="date-control">
            <input
              ref={input}
              id={inputId}
              type="text"
              inputMode="numeric"
              placeholder="ДД.ММ.ГГГГ"
              value={displayValue}
              required={required}
              aria-invalid={showError && invalid ? true : undefined}
              aria-describedby={showError && invalid ? errorId : undefined}
              onChange={(event) => changeText(event.target.value)}
              onBlur={() => setShowError(invalid)}
            />
            <Popover.Trigger
              type="button"
              className="date-trigger"
              aria-label={`Открыть календарь: ${label}`}
            >
              <CalendarIcon />
            </Popover.Trigger>
          </div>
        </Popover.Anchor>
        <Popover.Portal>
          <Popover.Content
            className="calendar-popover"
            aria-label={`Календарь: ${label}`}
            align="start"
            sideOffset={6}
            collisionPadding={12}
            onOpenAutoFocus={(event) => event.preventDefault()}
          >
            <DayPicker
              mode="single"
              locale={ru}
              autoFocus
              navLayout="after"
              showOutsideDays
              defaultMonth={selected}
              selected={selected}
              onSelect={selectDate}
              labels={{
                labelNext: () => "Следующий месяц",
                labelPrevious: () => "Предыдущий месяц",
                labelDayButton: (date, modifiers) =>
                  [calendarDateLabel.format(date), modifiers.today && "сегодня", modifiers.selected && "выбрано"]
                    .filter(Boolean)
                    .join(", "),
              }}
            />
            <div className="calendar-actions">
              <button type="button" onClick={() => selectDate(undefined)}>Очистить</button>
              <button type="button" onClick={() => selectDate(new Date())}>Сегодня</button>
            </div>
          </Popover.Content>
        </Popover.Portal>
      </Popover.Root>
      {showError && invalid && (
        <p id={errorId} className="date-field-error">{invalidDateMessage}</p>
      )}
    </div>
  );
}
