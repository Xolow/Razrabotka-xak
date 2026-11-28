"use client";

import { DayPicker } from "@daypicker/react";
import { ru } from "@daypicker/react/locale/ru";
import * as Popover from "@radix-ui/react-popover";
import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";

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

function formatDigits(digits: string) {
  return [digits.slice(0, 2), digits.slice(2, 4), digits.slice(4)]
    .filter(Boolean)
    .join(".");
}

function displayDate(value: string) {
  return value.split("-").reverse().join(".");
}

function normaliseInput(raw: string): {
  text: string;
  date?: Date;
  complete: boolean;
  masked?: boolean;
} {
  const text = raw.trim();
  if (/^\d{4}-\d{2}-\d{2}$/.test(text)) {
    const date = parseDate(text);
    return { text: date ? displayDate(text) : text, date, complete: true };
  }

  const delimited = /^(\d{1,2})([./])(\d{1,2})\2(\d{4})$/.exec(text);
  if (delimited) {
    const [, day, , month, year] = delimited;
    const date = parseDate(`${year}-${month.padStart(2, "0")}-${day.padStart(2, "0")}`);
    return { text, date, complete: true };
  }

  if (/^\d{1,8}$|^\d{2}\.\d{0,3}$|^\d{2}\.\d{2}\.\d{0,4}$/.test(text)) {
    const digits = text.replace(/\./g, "");
    const complete = digits.length === 8;
    const date = complete
      ? parseDate(`${digits.slice(4)}-${digits.slice(2, 4)}-${digits.slice(0, 2)}`)
      : undefined;
    return { text: formatDigits(digits), date, complete, masked: true };
  }

  return { text, complete: text.length >= 8 };
}

function caretForDigitCount(text: string, digitCount: number) {
  if (digitCount <= 2) return digitCount;
  if (digitCount <= 4) return digitCount + 1;
  return Math.min(text.length, digitCount + 2);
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
  onInvalidChange?: (invalid: boolean) => void;
  required?: boolean;
  portalContainer?: HTMLElement | null;
};

export function DateField({ label, value, onChange, onInvalidChange, required, portalContainer }: DateFieldProps) {
  const inputId = useId();
  const errorId = `${inputId}-error`;
  const input = useRef<HTMLInputElement>(null);
  const pendingCaret = useRef<number | null>(null);
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState<{ base: string; text: string } | null>(null);
  const [showError, setShowError] = useState(false);
  const invalidDraft = draft?.base === value ? draft.text : null;
  const selected = parseDate(value);
  const displayValue = invalidDraft ?? displayDate(value);
  const invalid = invalidDraft !== null;

  useEffect(() => {
    input.current?.setCustomValidity(invalid ? invalidDateMessage : "");
    onInvalidChange?.(invalid);
  }, [invalid, onInvalidChange]);

  useLayoutEffect(() => {
    if (pendingCaret.current !== null && input.current) {
      input.current.setSelectionRange(pendingCaret.current, pendingCaret.current);
      pendingCaret.current = null;
    }
  });

  function changeText(raw: string, caret: number | null) {
    setShowError(false);
    const { text, date, complete, masked } = normaliseInput(raw);
    pendingCaret.current = null;
    if (masked && caret !== null) {
      const digitsBeforeCaret = raw.slice(0, caret).replace(/\D/g, "").length;
      pendingCaret.current = caretForDigitCount(text, digitsBeforeCaret);
    }

    if (!text || date) {
      setDraft(null);
      onChange(date ? isoDate(date) : "");
    } else {
      setDraft({ base: value, text });
      if (complete) setShowError(true);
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
              onChange={(event) => changeText(event.target.value, event.currentTarget.selectionStart)}
              onBlur={() => setShowError(invalid)}
              onInvalid={() => setShowError(true)}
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
        <Popover.Portal container={portalContainer}>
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
        <p id={errorId} className="date-field-error" role="alert">{invalidDateMessage}</p>
      )}
    </div>
  );
}
