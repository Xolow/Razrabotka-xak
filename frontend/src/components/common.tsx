"use client";
import { useEffect, useState, type ReactNode } from "react";
import { ApiError } from "@/api/client";
export function useLoad<T>(loader: () => Promise<T>, deps: unknown[]) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [version, setVersion] = useState(0);
  useEffect(() => {
    let active = true;
    setLoading(true);
    setError("");
    loader()
      .then((x) => {
        if (active) setData(x);
      })
      .catch((e) => {
        if (active) setError(message(e));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    }; // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, version]);
  return { data, error, loading, reload: () => setVersion((x) => x + 1) };
}
export function message(e: unknown) {
  return e instanceof ApiError
    ? `${e.message}${e.code ? ` (${e.code})` : ""}${e.requestId ? ` — запрос ${e.requestId}` : ""}`
    : e instanceof Error
      ? e.message
      : "Неизвестная ошибка";
}
export function State({
  loading,
  error,
  children,
}: {
  loading: boolean;
  error: string;
  children: ReactNode;
}) {
  return (
    <>
      {loading && <p role="status">Загрузка…</p>}
      {error && <p role="alert">{error}</p>}
      {!loading && !error && children}
    </>
  );
}
export function Pager({
  offset,
  total,
  onChange,
}: {
  offset: number;
  total: number;
  onChange: (n: number) => void;
}) {
  return (
    <p className="pagination">
      <button
        disabled={offset === 0}
        onClick={() => onChange(Math.max(0, offset - 50))}
      >
        Назад
      </button>{" "}
      <span>
        {total
          ? `${offset + 1}–${Math.min(offset + 50, total)} из ${total}`
          : "Нет записей"}
      </span>
      <button
        disabled={offset + 50 >= total}
        onClick={() => onChange(offset + 50)}
      >
        Далее
      </button>
    </p>
  );
}
export function Table({
  headers,
  rows,
}: {
  headers: string[];
  rows: ReactNode[][];
}) {
  return (
    <div
      className="table-frame"
      role="region"
      aria-label="Таблица данных"
      tabIndex={0}
    >
      <table>
        <thead>
          <tr>
            {headers.map((h) => (
              <th key={h} scope="col">
                {h || <span className="sr-only">Действия</span>}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.length === 0 && (
            <tr>
              <td colSpan={headers.length} className="table-empty">Нет данных.</td>
            </tr>
          )}
          {rows.map((row, i) => (
            <tr key={i}>
              {row.map((cell, j) => (
                <td key={j}>{cell}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
export function ErrorText({ value }: { value: string }) {
  return value ? <p role="alert">{value}</p> : null;
}
