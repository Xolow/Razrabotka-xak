"use client";

import * as Popover from "@radix-ui/react-popover";
import { useEffect, useRef, useState, type ReactNode } from "react";
import * as api from "@/api/analytics";
import { ErrorText, message, State, useLoad } from "@/components/common";
import { DateField } from "@/components/date-field";
import type { Report } from "@/types";
import {
  DashboardBoard,
  dashboardColumns,
  dashboardMaxHeight,
  type DashboardItem,
} from "./dashboard-board";
import {
  ChartWidget,
  DetailWidget,
  EventPickerWidget,
  MetricWidget,
  ReportTableWidget,
} from "./widget-content";
import styles from "./analytics.module.css";

const catalog = [
  { id: "event-count", title: "Всего мероприятий", width: 3, minWidth: 3, minHeight: 136 },
  { id: "capacity", title: "Всего мест", width: 3, minWidth: 3, minHeight: 136 },
  { id: "occupied", title: "Занято мест", width: 3, minWidth: 3, minHeight: 136 },
  { id: "visits", title: "Посещения", width: 3, minWidth: 3, minHeight: 136 },
  { id: "chart", title: "Заполненность и посещаемость", width: 7, minWidth: 4, minHeight: 235 },
  { id: "picker", title: "Выберите мероприятие", width: 5, minWidth: 4, minHeight: 230 },
  { id: "events", title: "Мероприятия", width: 12, minWidth: 4, minHeight: 250 },
  { id: "attendance", title: "Посещаемость прошедших мероприятий", width: 12, minWidth: 4, minHeight: 250 },
  { id: "report", title: "Отчёт о мероприятии", width: 12, minWidth: 4, minHeight: 250 },
] as const;

type WidgetId = (typeof catalog)[number]["id"];
type Placement = DashboardItem<WidgetId>;
const defaultLayout: Placement[] = catalog
  .filter((widget) => widget.id !== "report")
  .map(({ id, width }) => ({ id, width }));
const storageKey = "studentclub.analytics.layout.v1";

function readLayout(): Placement[] {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(storageKey) ?? "null");
    if (!Array.isArray(saved)) return defaultLayout;

    const layout: Placement[] = [];
    const seen = new Set<WidgetId>();
    for (const item of saved) {
      if (item === null || typeof item !== "object") continue;
      const widget = catalog.find(({ id }) => id === item.id);
      if (!widget || seen.has(widget.id)) continue;

      const width =
        typeof item.width === "number" && Number.isFinite(item.width)
          ? Math.max(widget.minWidth, Math.min(dashboardColumns, Math.round(item.width)))
          : widget.width;
      const height =
        typeof item.height === "number" && Number.isFinite(item.height)
          ? Math.max(widget.minHeight, Math.min(dashboardMaxHeight, Math.round(item.height)))
          : undefined;
      layout.push({ id: widget.id, width, height });
      seen.add(widget.id);
    }
    return saved.length && !layout.length ? defaultLayout : layout;
  } catch {
    return defaultLayout;
  }
}

export default function Analytics() {
  const [layout, setLayout] = useState<Placement[] | null>(null);
  const [showCatalog, setShowCatalog] = useState(false);
  const [asOf, setAsOf] = useState("");
  const [dateInvalid, setDateInvalid] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [error, setError] = useState("");
  const [filter, setFilter] = useState("");
  const [selectedId, setSelectedId] = useState("");
  const [reportId, setReportId] = useState("");
  const reportTarget = useRef<HTMLDivElement>(null);
  const catalogButton = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    setLayout(readLayout());
  }, []);

  useEffect(() => {
    if (!layout) return;
    try {
      localStorage.setItem(storageKey, JSON.stringify(layout));
    } catch {
      // The dashboard remains editable when browser storage is unavailable.
    }
  }, [layout]);

  const events = useLoad(() => api.events(asOf), [asOf]);
  const attendance = useLoad(() => api.attendance(asOf), [asOf]);
  const report = useLoad(
    async () => reportId ? { asOf, value: await api.event(reportId, asOf) } : null,
    [reportId, asOf],
  );
  const placements = layout ?? defaultLayout;
  const items = events.data ?? [];
  const query = filter.trim().toLocaleLowerCase("ru-RU");
  const filtered = items.filter(({ title, external_id }) =>
    [title, external_id].some((value) => value?.toLocaleLowerCase("ru-RU").includes(query)),
  );
  const pickerVisible = placements.some(({ id }) => id === "picker");
  const reportVisible = placements.some(({ id }) => id === "report");
  const candidates = pickerVisible ? filtered : items;
  const selected = candidates.find(({ id }) => id === selectedId) ?? candidates[0];
  const currentReport = report.data?.asOf === asOf && report.data.value.id === reportId
    ? report.data.value
    : null;
  const availableWidgets = catalog.filter(
    (widget) => !placements.some(({ id }) => id === widget.id),
  );

  useEffect(() => {
    if (reportId && reportVisible) reportTarget.current?.scrollIntoView({ block: "nearest" });
  }, [reportId, reportVisible]);

  function addWidget(id: WidgetId) {
    const widget = catalog.find((entry) => entry.id === id);
    if (!widget) return;
    setLayout((current) => {
      const widgets = current ?? defaultLayout;
      return widgets.some((item) => item.id === id)
        ? widgets
        : [...widgets, { id, width: widget.width }];
    });
  }

  function resizeWidget(id: WidgetId, size: Pick<Placement, "width" | "height">) {
    setLayout((current) =>
      (current ?? defaultLayout).map((item) => item.id === id ? { ...item, ...size } : item),
    );
  }

  function moveWidget(id: WidgetId, target: WidgetId) {
    setLayout((current) => {
      const widgets = current ?? defaultLayout;
      const from = widgets.findIndex((item) => item.id === id);
      const to = widgets.findIndex((item) => item.id === target);
      if (from === -1 || to === -1 || from === to) return widgets;

      const next = Array.from(widgets);
      const [item] = next.splice(from, 1);
      next.splice(to, 0, item);
      return next;
    });
  }

  function removeWidget(id: WidgetId) {
    catalogButton.current?.focus({ preventScroll: true });
    setLayout((current) => (current ?? defaultLayout).filter((item) => item.id !== id));
  }

  function openReport(id: string) {
    setReportId(id);
    addWidget("report");
    if (id === reportId) reportTarget.current?.scrollIntoView({ block: "nearest" });
  }

  async function exportReport(id = "") {
    if (dateInvalid || exporting) return;
    setError("");
    setExporting(true);
    try {
      await api.exportReport(id, asOf);
    } catch (error) {
      setError(message(error));
    } finally {
      setExporting(false);
    }
  }

  function fromEvents(content: ReactNode) {
    return <State {...events}>{content}</State>;
  }

  function sum(field: "capacity" | "occupied_places" | "available_places" | "attended" | "cancelled" | "active_registrations") {
    return items.reduce((total, item) => total + (item[field] ?? 0), 0);
  }

  function renderWidget(id: WidgetId, { height }: Pick<Placement, "height">) {
    switch (id) {
      case "event-count":
        return fromEvents(
          <MetricWidget
            value={items.length}
            caption="Всего в списке"
            details={[
              {
                label: "С доступными местами",
                value: items.filter((event) => (event.available_places ?? 0) > 0).length,
              },
              {
                label: "С подтверждёнными посещениями",
                value: items.filter((event) => event.attended > 0).length,
              },
            ]}
          />,
        );
      case "capacity":
        return fromEvents(
          <MetricWidget
            value={sum("capacity")}
            caption="Вместимость мероприятий"
            details={[
              { label: "Занятые места", value: sum("occupied_places") },
              { label: "Свободные места", value: sum("available_places") },
            ]}
          />,
        );
      case "occupied":
        return fromEvents(
          <MetricWidget
            value={sum("occupied_places")}
            caption="По всем мероприятиям"
            details={[
              { label: "Активные регистрации", value: sum("active_registrations") },
              { label: "Отменённые регистрации", value: sum("cancelled") },
            ]}
          />,
        );
      case "visits":
        return fromEvents(
          <MetricWidget
            value={sum("attended")}
            caption="Подтверждено"
            details={[
              { label: "Мероприятия с посещениями", value: items.filter((event) => event.attended > 0).length },
            ]}
          />,
        );
      case "chart":
        return fromEvents(<ChartWidget selected={selected} hasFilter={pickerVisible && !!query} />);
      case "picker":
        return fromEvents(
          <EventPickerWidget
            filter={filter}
            onFilter={setFilter}
            items={filtered}
            height={height}
            selectedId={selected?.id}
            onSelect={setSelectedId}
          />,
        );
      case "events":
        return fromEvents(
          <ReportTableWidget reports={items} height={height} onReport={openReport} />,
        );
      case "attendance":
        return (
          <State {...attendance}>
            <ReportTableWidget
              reports={attendance.data ?? []}
              height={height}
              onReport={openReport}
            />
          </State>
        );
      case "report":
        return (
          <div ref={reportTarget}>
            {reportId && report.loading && <p role="status">Загрузка отчёта…</p>}
            <ErrorText value={reportId ? report.error : ""} />
            <DetailWidget
              report={currentReport}
              selectedId={reportId}
              items={items}
              onReport={openReport}
              exportDisabled={dateInvalid || exporting}
              onExport={() => {
                if (currentReport) void exportReport(currentReport.id);
              }}
            />
          </div>
        );
    }
  }

  return (
    <div className={styles.page}>
      <header className={styles.header}>
        <h1>Аналитика</h1>
        <div className={styles.actions}>
          <DateField
            label="На дату"
            value={asOf}
            onChange={setAsOf}
            onInvalidChange={setDateInvalid}
          />
          <button type="button" disabled={dateInvalid || exporting} onClick={() => void exportReport()}>
            Экспорт Excel
          </button>
          <Popover.Root open={showCatalog} onOpenChange={setShowCatalog}>
            <Popover.Trigger ref={catalogButton} className={styles.primary} type="button" disabled={!layout}>
              Добавить виджет <span aria-hidden="true">▾</span>
            </Popover.Trigger>
            <Popover.Portal>
              <Popover.Content className={styles.catalog} align="end" sideOffset={8} collisionPadding={12} aria-label="Доступные виджеты">
                {availableWidgets.length ? availableWidgets.map(({ id, title }) => (
                  <button
                    key={id}
                    type="button"
                    onClick={() => {
                      addWidget(id);
                      setShowCatalog(false);
                    }}
                  >
                    {title}
                  </button>
                )) : <p>Все виджеты добавлены.</p>}
              </Popover.Content>
            </Popover.Portal>
          </Popover.Root>
        </div>
      </header>
      <ErrorText value={error} />
      {layout?.length === 0 && (
        <p className={styles.empty}>Дашборд пуст. Выберите карточки в меню «Добавить виджет».</p>
      )}
      {layout && (
        <DashboardBoard
          catalog={catalog}
          layout={layout}
          onResize={resizeWidget}
          onMove={moveWidget}
          onRemove={removeWidget}
          renderWidget={renderWidget}
        />
      )}
    </div>
  );
}
