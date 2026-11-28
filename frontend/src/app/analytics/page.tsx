"use client";
import { registrationStatus } from "@/components/status";
import { DateField } from "@/components/date-field";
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
import styles from "./analytics.module.css";
const percent = (value: number | null | undefined) =>
  value == null ? "—" : `${value.toLocaleString("ru-RU")}%`;
const width = (value: number | null | undefined) =>
  `${Math.min(100, Math.max(0, value ?? 0))}%`;
export default function Analytics() {
  const [offset, setOffset] = useState(0);
  const [asOf, setAsOf] = useState("");
  const [attendanceOffset, setAttendanceOffset] = useState(0);
  const [detail, setDetail] = useState<Report | null>(null);
  const [error, setError] = useState("");
  const [filter, setFilter] = useState("");
  const [selectedId, setSelectedId] = useState("");
  const [expanded, setExpanded] = useState(false);
  const events = useLoad(() => api.events(offset, asOf), [offset, asOf]);
  const attendance = useLoad(
    () => api.attendance(asOf, attendanceOffset),
    [asOf, attendanceOffset],
  );
  const items = events.data?.items || [];
  const filtered = items.filter((item) =>
    item.title
      .toLocaleLowerCase("ru-RU")
      .includes(filter.trim().toLocaleLowerCase("ru-RU")),
  );
  const selected =
    filtered.find((item) => item.id === selectedId) || filtered[0];
  const sum = (field: "capacity" | "occupied_places" | "attended") =>
    items.reduce((total, item) => total + item[field], 0);
  async function act(fn: () => Promise<unknown>) {
    try {
      setError("");
      await fn();
    } catch (e) {
      setError(message(e));
    }
  }
  function rows(reports: Report[]) {
    return reports.map((report) => [
      report.title,
      report.event_datetime,
      report.capacity,
      report.occupied_places,
      report.available_places,
      report.attended,
      report.cancelled,
      <button
        key={report.id}
        onClick={() =>
          act(async () => setDetail(await api.event(report.id, asOf)))
        }
      >
        Отчёт
      </button>,
    ]);
  }
  const headers = [
    "Название",
    "Дата",
    "Вместимость",
    "Занято",
    "Свободно",
    "Посещения",
    "Отмены",
    "",
  ];
  return (
    <div className={styles.page}>
      <header className={styles.header}>
        <div>
          <h1>Аналитика</h1>
          <p>
            Текущие регистрации и посещения. Дата определяет, какие мероприятия
            считаются прошедшими.
          </p>
        </div>
        <div className={styles.actions}>
          <DateField
            label="На дату"
            value={asOf}
            onChange={(date) => {
              setAsOf(date);
              setOffset(0);
              setAttendanceOffset(0);
              setDetail(null);
            }}
          />
          <button
            className={styles.primary}
            onClick={() => act(() => api.exportReport("", asOf))}
          >
            Экспорт Excel ↗
          </button>
        </div>
      </header>
      <ErrorText value={error} />
      <State {...events}>
        <div className={styles.summaryHeading}>
          <span>ОБЗОР</span>
          <span>
            Текущая страница · {items.length} из {events.data?.total || 0}{" "}
            мероприятий
          </span>
        </div>
        <div className={styles.metrics}>
          <div>
            <span>Мероприятия</span>
            <strong>{items.length}</strong>
            <small>на текущей странице</small>
          </div>
          <div>
            <span>Всего мест</span>
            <strong>{sum("capacity")}</strong>
            <small>вместимость мероприятий</small>
          </div>
          <div>
            <span>Занято мест</span>
            <strong>{sum("occupied_places")}</strong>
            <small>текущие регистрации</small>
          </div>
          <div>
            <span>Посещения</span>
            <strong>{sum("attended")}</strong>
            <small>подтверждено</small>
          </div>
        </div>
        <div
          className={`${styles.visualGrid} ${expanded ? styles.expanded : ""}`}
        >
          <section className={styles.chart} aria-labelledby="chart-title">
            <div className={styles.cardHead}>
              <div>
                <span className={styles.eyebrow}>ПОКАЗАТЕЛИ МЕРОПРИЯТИЯ</span>
                <h2 id="chart-title">Заполненность и посещаемость</h2>
              </div>
              <button
                aria-expanded={expanded}
                onClick={() => setExpanded(!expanded)}
              >
                {expanded ? "Свернуть ↙" : "На всю ширину ↗"}
              </button>
            </div>
            {selected ? (
              <>
                <p className={styles.chartTitle}>{selected.title}</p>
                <p className={styles.muted}>{selected.event_datetime}</p>
                <div className={styles.barGroup}>
                  <div className={styles.barLabel}>
                    <span>
                      Заполненность <small>· занято / вместимость</small>
                    </span>
                    <strong>{percent(selected.occupancy_rate)}</strong>
                  </div>
                  <div className={styles.track}>
                    <div
                      className={styles.blueBar}
                      style={{ width: width(selected.occupancy_rate) }}
                    />
                  </div>
                  <p>
                    {selected.occupied_places} из {selected.capacity} мест
                  </p>
                </div>
                <div className={styles.barGroup}>
                  <div className={styles.barLabel}>
                    <span>
                      Посещаемость <small>· посещения / занято</small>
                    </span>
                    <strong>{percent(selected.attendance_rate)}</strong>
                  </div>
                  <div className={styles.track}>
                    <div
                      className={styles.lightBar}
                      style={{ width: width(selected.attendance_rate) }}
                    />
                  </div>
                  <p>
                    {selected.attendance_rate == null
                      ? "Данные о посещаемости недоступны"
                      : `${selected.attended} посещений`}
                  </p>
                </div>
              </>
            ) : (
              <p className={styles.empty}>
                {filter
                  ? "Мероприятия по запросу не найдены."
                  : "Нет мероприятий для отображения."}
              </p>
            )}
          </section>
          <section className={styles.picker} aria-labelledby="picker-title">
            <div className={styles.cardHead}>
              <div>
                <span className={styles.eyebrow}>ВЫБОР ДЛЯ ГРАФИКА</span>
                <h2 id="picker-title">Выберите мероприятие</h2>
              </div>
              <span className={styles.count}>{filtered.length}</span>
            </div>
            <label className={styles.search}>
              Поиск на текущей странице
              <input
                type="search"
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
                placeholder="Название мероприятия"
              />
            </label>
            <div className={styles.eventList}>
              {filtered.map((item) => (
                <button
                  key={item.id}
                  className={styles.eventChoice}
                  aria-pressed={selected?.id === item.id}
                  onClick={() => setSelectedId(item.id)}
                >
                  <span>
                    {item.title}
                    <small>{item.event_datetime}</small>
                  </span>
                  <span>↗</span>
                </button>
              ))}
            </div>
            {!filtered.length && (
              <p className={styles.empty}>Нет мероприятий.</p>
            )}
          </section>
        </div>
      </State>
      <section className={styles.tableSection}>
        <div className={styles.sectionHead}>
          <div>
            <span className={styles.eyebrow}>ПОЛНЫЙ СПИСОК</span>
            <h2>Мероприятия</h2>
          </div>
          <p>Подробные данные и отчёты</p>
        </div>
        <State {...events}>
          <Table headers={headers} rows={rows(items)} />
          <Pager
            offset={offset}
            total={events.data?.total || 0}
            onChange={setOffset}
          />
        </State>
      </section>
      <section className={styles.tableSection}>
        <div className={styles.sectionHead}>
          <div>
            <span className={styles.eyebrow}>ИСТОРИЯ</span>
            <h2>Посещаемость прошедших мероприятий</h2>
          </div>
        </div>
        <State {...attendance}>
          <Table headers={headers} rows={rows(attendance.data?.items || [])} />
          <Pager
            offset={attendanceOffset}
            total={attendance.data?.total || 0}
            onChange={setAttendanceOffset}
          />
        </State>
      </section>
      {detail && (
        <section className={styles.tableSection}>
          <h2>Отчёт: {detail.title}</h2>
          <p>
            Действующие регистрации: {detail.active_registrations}; посещения:{" "}
            {detail.attended}; отмены: {detail.cancelled}; неподтверждённая
            посещаемость: {detail.unconfirmed_attendance ?? "—"}
          </p>
          <p>
            Заполненность: {percent(detail.occupancy_rate)}; посещаемость:{" "}
            {percent(detail.attendance_rate)}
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
    </div>
  );
}
