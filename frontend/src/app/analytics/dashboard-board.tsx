"use client";

import {
  useRef,
  useState,
  type CSSProperties,
  type KeyboardEvent,
  type PointerEvent,
  type ReactNode,
} from "react";
import styles from "./dashboard-board.module.css";

export type DashboardItem<Id extends string> = {
  id: Id;
  width: number;
  height?: number;
};

export type DashboardWidgetDefinition<Id extends string> = {
  id: Id;
  title: string;
  width: number;
  minWidth?: number;
  minHeight?: number;
};

type BoardProps<Id extends string> = {
  catalog: readonly DashboardWidgetDefinition<Id>[];
  layout: readonly DashboardItem<Id>[];
  onResize: (id: Id, size: Pick<DashboardItem<Id>, "width" | "height">) => void;
  onMove: (id: Id, target: Id) => void;
  onRemove: (id: Id) => void;
  renderWidget: (id: Id, size: Pick<DashboardItem<Id>, "width" | "height">) => ReactNode;
};

type Resize<Id extends string> = {
  id: Id;
  pointer: number;
  axis: "width" | "corner";
  x: number;
  y: number;
  cardHeight: number;
  item: DashboardItem<Id>;
  definition: DashboardWidgetDefinition<Id>;
  current: DashboardItem<Id>;
};

type Move<Id extends string> = { id: Id; pointer: number; target?: Id };

export const dashboardColumns = 12;
export const dashboardMaxHeight = 1200;
const clamp = (value: number, min: number, max: number) =>
  Math.max(min, Math.min(max, value));

function cardHeight(button: HTMLButtonElement) {
  return button.closest("section")?.getBoundingClientRect().height ?? 240;
}

function horizontalResizeEnabled(board: HTMLElement) {
  return getComputedStyle(board).getPropertyValue("--stacked").trim() !== "1";
}

export function DashboardBoard<Id extends string>({
  catalog,
  layout,
  onResize,
  onMove,
  onRemove,
  renderWidget,
}: BoardProps<Id>) {
  const board = useRef<HTMLDivElement>(null);
  const gesture = useRef<Resize<Id> | Move<Id> | null>(null);
  const [preview, setPreview] = useState<DashboardItem<Id> | null>(null);
  const [dragged, setDragged] = useState<Move<Id> | null>(null);
  const definitions = new Map(catalog.map((widget) => [widget.id, widget]));

  function capture(event: PointerEvent<HTMLButtonElement>) {
    if (event.button !== 0 || !event.isPrimary || gesture.current) return false;

    event.preventDefault();
    event.currentTarget.focus({ preventScroll: true });
    event.currentTarget.setPointerCapture(event.pointerId);
    return true;
  }

  function startResize(
    event: PointerEvent<HTMLButtonElement>,
    item: DashboardItem<Id>,
    definition: DashboardWidgetDefinition<Id>,
    axis: Resize<Id>["axis"],
  ) {
    if (!capture(event)) return;
    gesture.current = {
      id: item.id,
      pointer: event.pointerId,
      axis,
      x: event.clientX,
      y: event.clientY,
      cardHeight: cardHeight(event.currentTarget),
      item,
      definition,
      current: item,
    };
  }

  function startMove(event: PointerEvent<HTMLButtonElement>, id: Id) {
    if (!capture(event)) return;
    const move = { id, pointer: event.pointerId };
    gesture.current = move;
    setDragged(move);
  }

  function movePointer(event: PointerEvent<HTMLButtonElement>) {
    const active = gesture.current;
    const grid = board.current;
    if (!active || active.pointer !== event.pointerId || !grid) return;

    if (!("axis" in active)) {
      const element = document.elementFromPoint(event.clientX, event.clientY);
      const card = element?.closest<HTMLElement>("[data-dashboard-widget]");
      const target = layout.find((item) => item.id === card?.dataset.dashboardWidget)?.id;
      if (target !== active.target) {
        active.target = target;
        setDragged({ ...active });
      }
      return;
    }

    const { x, y, item, definition } = active;
    const dx = event.clientX - x;
    const dy = event.clientY - y;
    let width = item.width;
    let height = item.height;
    if (horizontalResizeEnabled(grid) && Math.abs(dx) > 3) {
      const gap = parseFloat(getComputedStyle(grid).columnGap) || 0;
      const columnStep = (grid.clientWidth + gap) / dashboardColumns;
      width = dx > 0 && event.clientX >= grid.getBoundingClientRect().right - 16
        ? dashboardColumns
        : clamp(item.width + Math.round(dx / columnStep), definition.minWidth ?? 3, dashboardColumns);
    }
    if (active.axis === "corner" && Math.abs(dy) > 3) {
      height = Math.round(clamp(active.cardHeight + dy, definition.minHeight ?? 240, dashboardMaxHeight));
    }
    if (width !== active.current.width || height !== active.current.height) {
      active.current = { id: active.id, width, height };
      setPreview(active.current);
    }
  }

  function finish(event: PointerEvent<HTMLButtonElement>, cancelled = false) {
    const active = gesture.current;
    if (!active || active.pointer !== event.pointerId) return;

    gesture.current = null;
    setPreview(null);
    setDragged(null);

    if (cancelled) return;
    if ("axis" in active) {
      const { item, current } = active;
      if (item.width !== current.width || item.height !== current.height) {
        onResize(item.id, { width: current.width, height: current.height });
      }
    } else if (active.target && active.target !== active.id) {
      onMove(active.id, active.target);
    }
  }

  function resizeKey(
    event: KeyboardEvent<HTMLButtonElement>,
    item: DashboardItem<Id>,
    definition: DashboardWidgetDefinition<Id>,
  ) {
    const minWidth = definition.minWidth ?? 3;
    const minHeight = definition.minHeight ?? 240;
    const currentHeight = item.height ?? cardHeight(event.currentTarget);
    const canResizeWidth = board.current && horizontalResizeEnabled(board.current);
    let { width, height } = item;
    switch (event.key) {
      case "Home":
        if (canResizeWidth) width = minWidth;
        break;
      case "End":
        if (canResizeWidth) width = dashboardColumns;
        break;
      case "ArrowLeft":
        if (canResizeWidth) width = clamp(width - 1, minWidth, dashboardColumns);
        break;
      case "ArrowRight":
        if (canResizeWidth) width = clamp(width + 1, minWidth, dashboardColumns);
        break;
      case "ArrowUp":
        height = Math.round(clamp(currentHeight - 40, minHeight, dashboardMaxHeight));
        break;
      case "ArrowDown":
        height = Math.round(clamp(currentHeight + 40, minHeight, dashboardMaxHeight));
        break;
      default:
        return;
    }
    event.preventDefault();
    if (width !== item.width || height !== item.height) onResize(item.id, { width, height });
  }

  function moveKey(event: KeyboardEvent<HTMLButtonElement>, index: number, id: Id) {
    if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(event.key)) return;
    event.preventDefault();
    const direction = event.key === "ArrowLeft" || event.key === "ArrowUp" ? -1 : 1;
    const target = layout[index + direction];
    if (target) onMove(id, target.id);
  }

  const pointerHandlers = {
    onPointerMove: movePointer,
    onPointerUp: finish,
    onPointerCancel: (event: PointerEvent<HTMLButtonElement>) => finish(event, true),
    onLostPointerCapture: (event: PointerEvent<HTMLButtonElement>) => finish(event, true),
  };

  return (
    <div ref={board} className={styles.board}>
      {layout.map((item, index) => {
        const definition = definitions.get(item.id);
        if (!definition) return null;

        const current = preview?.id === item.id ? preview : item;
        const titleId = "dashboard-widget-" + item.id;
        const style = {
          "--widget-width": current.width,
          "--widget-height": current.height === undefined ? undefined : current.height + "px",
          "--widget-min-height": (definition.minHeight ?? 240) + "px",
        } as CSSProperties;

        return (
          <section
            key={item.id}
            data-dashboard-widget={item.id}
            data-dragging={dragged?.id === item.id || undefined}
            data-drop-target={dragged?.target === item.id && dragged.id !== item.id || undefined}
            aria-labelledby={titleId}
            className={styles.card}
            style={style}
          >
            <header className={styles.header}>
              <button
                type="button"
                className={styles.grip}
                aria-label={"Переместить «" + definition.title + "»"}
                title="Перетащите виджет или используйте стрелки"
                onPointerDown={(event) => startMove(event, item.id)}
                onKeyDown={(event) => moveKey(event, index, item.id)}
                {...pointerHandlers}
              >
                <span aria-hidden="true">⠿</span>
              </button>
              <h2 id={titleId}>{definition.title}</h2>
              <button
                type="button"
                className={styles.remove}
                aria-label={"Убрать «" + definition.title + "»"}
                title="Убрать виджет"
                onClick={() => onRemove(item.id)}
              >
                <span aria-hidden="true">×</span>
              </button>
            </header>
            <div className={styles.body}>{renderWidget(item.id, { width: current.width, height: current.height })}</div>
            <button
              type="button"
              className={styles.edge}
              aria-label={"Изменить размер «" + definition.title + "»"}
              title="Потяните за правый край для изменения ширины"
              onPointerDown={(event) => startResize(event, item, definition, "width")}
              onKeyDown={(event) => resizeKey(event, item, definition)}
              {...pointerHandlers}
            />
            <button
              type="button"
              className={styles.corner}
              aria-label={"Изменить ширину и высоту «" + definition.title + "»"}
              title="Потяните за угол для изменения размера виджета"
              onPointerDown={(event) => startResize(event, item, definition, "corner")}
              onKeyDown={(event) => resizeKey(event, item, definition)}
              {...pointerHandlers}
            >
              <span aria-hidden="true">◢</span>
            </button>
          </section>
        );
      })}
    </div>
  );
}
