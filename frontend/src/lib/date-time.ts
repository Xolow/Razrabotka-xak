/** Format an event timestamp in the browser's local time zone, as in the event form. */
export function formatEventDateTime(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  const pad = (part: number) => String(part).padStart(2, "0");
  const year = String(date.getFullYear()).padStart(4, "0");
  return `${pad(date.getDate())}.${pad(date.getMonth() + 1)}.${year}, ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}
