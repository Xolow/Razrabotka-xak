"use client";

import { useState } from "react";
import Link from "next/link";
import { formatEventDateTime } from "@/lib/date-time";
import { registrationStatus } from "@/components/status";
import type { Report, ReportParticipant } from "@/types";
import styles from "./widget-content.module.css";

function percent(value: number | null) {
  return value === null ? "—" : value.toLocaleString("ru-RU") + "%";
}

type Fact = { label: string; value: number | string };

function visibleRows(height: number | undefined, rowHeight: number) {
  return height === undefined ? 3 : Math.max(1, Math.floor((height - 170) / rowHeight));
}

function Facts({ className, items }: { className: string; items: readonly Fact[] }) {
  return (
    <dl className={className}>
      {items.map(({ label, value }) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>{typeof value === "number" ? value.toLocaleString("ru-RU") : value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function MetricWidget({
  value,
  caption,
  details,
}: {
  value: number;
  caption: string;
  details?: readonly Fact[];
}) {
  return (
    <div className={styles.container}>
      <div className={styles.metric}>
        <strong>{value.toLocaleString("ru-RU")}</strong>
        <small>{caption}</small>
        {details?.length ? <Facts className={styles.metricDetails} items={details} /> : null}
      </div>
    </div>
  );
}

function Rate({
  title,
  value,
  note,
  secondary,
}: {
  title: string;
  value: number | null;
  note: string;
  secondary?: boolean;
}) {
  const width = Math.max(0, Math.min(100, value ?? 0)) + "%";
  return (
    <div className={styles.barGroup}>
      <div className={styles.barLabel}>
        <span>{title}</span>
        <strong>{percent(value)}</strong>
      </div>
      <div className={styles.track} aria-hidden="true">
        <div className={secondary ? styles.lightBar : styles.blueBar} style={{ width }} />
      </div>
      <p className={styles.medium}>{note}</p>
    </div>
  );
}

export function ChartWidget({ selected, hasFilter }: { selected?: Report; hasFilter: boolean }) {
  if (!selected) {
    return <p>{hasFilter ? "Мероприятия по запросу не найдены." : "Нет мероприятий для отображения."}</p>;
  }

  return (
    <div className={styles.container}>
      <div className={styles.chart}>
        <p className={styles.chartTitle}><Link href={`/events/${selected.id}`}>{selected.title}</Link></p>
        <p className={styles.medium}>{formatEventDateTime(selected.event_datetime)}</p>
        <Rate
          title="Заполненность"
          value={selected.occupancy_rate}
          note={selected.occupied_places + " из " + selected.capacity + " мест"}
        />
        <Rate
          title="Посещаемость"
          value={selected.attendance_rate}
          note={selected.attendance_rate === null
            ? "Данные о посещаемости недоступны"
            : "Число посещений — " + selected.attended}
          secondary
        />
        <Facts
          className={styles.chartFacts}
          items={[
            { label: "Вместимость", value: selected.capacity },
            { label: "Свободных мест", value: selected.available_places ?? "—" },
            { label: "Посетили", value: selected.attended },
            { label: "Отмены", value: selected.cancelled },
            { label: "Не подтверждено", value: selected.unconfirmed_attendance ?? "—" },
          ]}
        />
      </div>
    </div>
  );
}

export function EventPickerWidget({
  filter,
  onFilter,
  items,
  selectedId,
  onSelect,
  height,
}: {
  filter: string;
  onFilter: (value: string) => void;
  items: readonly Report[];
  selectedId?: string;
  onSelect: (id: string) => void;
  height?: number;
}) {
  const limit = visibleRows(height, 60);
  return (
    <div className={styles.container}>
      <label className={styles.search}>
        Поиск мероприятия
        <input
          type="search"
          value={filter}
          onChange={(event) => onFilter(event.target.value)}
          placeholder="Название или внешний ID"
        />
      </label>
      <div className={styles.eventList}>
        {items.slice(0, limit).map((item) => (
          <div key={item.id} className={styles.eventChoice}>
            <span>
              <strong><Link href={`/events/${item.id}`}>{item.title}</Link></strong>
              <small className={`${styles.medium} ${styles.date}`}>{formatEventDateTime(item.event_datetime)}</small>
              <small className={styles.wide}>
                {item.location || "Место не указано"} · свободно {item.available_places ?? "—"}
              </small>
            </span>
            <button
              type="button"
              aria-label={`Показать на графике: ${item.title}`}
              aria-pressed={selectedId === item.id}
              onClick={() => onSelect(item.id)}
            >На график</button>
          </div>
        ))}
      </div>
      {items.length > limit && <p className={styles.count}>Показано {limit} из {items.length}. Уточните поиск или увеличьте виджет.</p>}
      {!items.length && <p>Нет мероприятий.</p>}
    </div>
  );
}

export function ReportTableWidget({
  reports,
  height,
  onReport,
}: {
  reports: readonly Report[];
  height?: number;
  onReport: (id: string) => void;
}) {
  const [filter, setFilter] = useState("");
  const query = filter.trim().toLocaleLowerCase("ru-RU");
  const filtered = reports.filter((report) =>
    report.title.toLocaleLowerCase("ru-RU").includes(query) ||
    (report.external_id ?? "").toLocaleLowerCase("ru-RU").includes(query),
  );
  const limit = visibleRows(height, 55);
  return (
    <div className={styles.container}>
      <label className={styles.search}>Поиск мероприятия
        <input type="search" value={filter} onChange={(event) => setFilter(event.target.value)} placeholder="Название или внешний ID" />
      </label>
      <div className={styles.tableScroll}>
        <table className={styles.reportTable}>
          <thead>
            <tr>
              <th scope="col">Название</th>
              <th scope="col" className={styles.columnMedium}>Дата</th>
              <th scope="col" className={styles.columnWide}>Вместимость</th>
              <th scope="col" className={styles.columnMedium}>Занято</th>
              <th scope="col" className={styles.columnWide}>Свободно</th>
              <th scope="col" className={styles.columnWide}>Посещения</th>
              <th scope="col" className={styles.columnWide}>Отмены</th>
              <th scope="col">Действия</th>
            </tr>
          </thead>
          <tbody>
            {filtered.length ? filtered.slice(0, limit).map((report) => (
              <tr key={report.id}>
                <td><Link href={`/events/${report.id}`}>{report.title}</Link></td>
                <td className={`${styles.columnMedium} ${styles.date}`}>{formatEventDateTime(report.event_datetime)}</td>
                <td className={styles.columnWide}>{report.capacity}</td>
                <td className={styles.columnMedium}>{report.occupied_places}</td>
                <td className={styles.columnWide}>{report.available_places ?? "—"}</td>
                <td className={styles.columnWide}>{report.attended}</td>
                <td className={styles.columnWide}>{report.cancelled}</td>
                <td>
                  <button type="button" onClick={() => onReport(report.id)}>Отчёт</button>
                </td>
              </tr>
            )) : <tr><td colSpan={8}>Нет данных.</td></tr>}
          </tbody>
        </table>
      </div>
      {filtered.length > limit && <p className={styles.count}>Показано {limit} из {filtered.length}. Уточните поиск или увеличьте виджет.</p>}
    </div>
  );
}

function Participants({
  title,
  participants,
}: {
  title: string;
  participants: readonly ReportParticipant[];
}) {
  return (
    <div>
      <h4>{title}</h4>
      <table className={styles.participantTable}>
        <thead><tr><th scope="col">Студент</th><th scope="col">Группа</th><th scope="col">Статус</th></tr></thead>
        <tbody>{participants.length ? participants.map((participant) => (
          <tr key={participant.id}>
            <td>{participant.full_name || participant.student_id}</td>
            <td>{participant.group_name || "—"}</td>
            <td>{registrationStatus(participant.status)}</td>
          </tr>
        )) : <tr><td colSpan={3}>Нет данных.</td></tr>}</tbody>
      </table>
    </div>
  );
}

export function DetailWidget({
  report,
  items,
  selectedId,
  onReport,
  exportDisabled,
  onExport,
}: {
  report: Report | null;
  items: readonly Report[];
  selectedId: string;
  onReport: (id: string) => void;
  exportDisabled: boolean;
  onExport: () => void;
}) {
  return (
    <div className={styles.container}>
      <label className={styles.search}>
        Мероприятие
        <select
          value={selectedId}
          onChange={(event) => {
            if (event.target.value) onReport(event.target.value);
          }}
        >
          <option value="" disabled>Выберите мероприятие</option>
          {selectedId && !items.some((item) => item.id === selectedId) && (
            <option value={selectedId}>{report?.id === selectedId ? report.title : "Выбранное мероприятие"}</option>
          )}
          {items.map((item) => <option key={item.id} value={item.id}>{item.title}</option>)}
        </select>
      </label>
      {report ? (
        <div className={styles.detail}>
          <h3>Отчёт: <Link href={`/events/${report.id}`}>{report.title}</Link></h3>
          <Facts
            className={styles.detailSummary}
            items={[
              { label: "Действующие регистрации", value: report.active_registrations },
              { label: "Посещения", value: report.attended },
              { label: "Отмены", value: report.cancelled },
              { label: "Посещение не подтверждено", value: report.unconfirmed_attendance ?? "—" },
              { label: "Заполненность", value: percent(report.occupancy_rate) },
              { label: "Посещаемость", value: percent(report.attendance_rate) },
            ]}
          />
          <Facts
            className={styles.detailFacts}
            items={[
              { label: "Дата", value: formatEventDateTime(report.event_datetime) },
              { label: "Место", value: report.location || "—" },
              { label: "Вместимость", value: report.capacity },
              { label: "Свободных мест", value: report.available_places ?? "—" },
            ]}
          />
          <button type="button" disabled={exportDisabled} onClick={onExport}>Экспорт мероприятия Excel</button>
          <details className={styles.participants}>
            <summary>Списки участников</summary>
            <Participants title="Участники" participants={report.participants ?? []} />
            <Participants title="Посещение не подтверждено" participants={report.unconfirmed_participants ?? []} />
            {report.no_show != null && (
              <Participants title="Неявки" participants={report.no_show_participants ?? []} />
            )}
          </details>
        </div>
      ) : <p>Выберите мероприятие для просмотра отчёта.</p>}
    </div>
  );
}
