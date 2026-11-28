"use client";

import { dashboard } from "@/api/analytics";
import { useLoad, State } from "@/components/common";
import { CheckCircle, Clock, LayoutGrid, Users, X } from "@/lib/icons";

const metrics = [
  { field: "students", label: "Студенты", icon: Users },
  { field: "events", label: "Мероприятия", icon: Clock },
  { field: "active_registrations", label: "Действующие регистрации", icon: CheckCircle },
  { field: "attended", label: "Посещения", icon: LayoutGrid },
  { field: "cancelled", label: "Отмены", icon: X },
] as const;

const formatNumber = new Intl.NumberFormat("ru-RU");

export default function Dashboard() {
  const state = useLoad(dashboard, []);
  const summary = state.data;

  return (
    <>
      <h1>Главная</h1>
      <State {...state}>
        {summary && (
          <dl className="divide-y divide-white/[0.06] overflow-hidden rounded-[18px] bg-[#1a1c22]">
            {metrics.map(({ field, label, icon: Icon }) => (
              <div className="flex min-h-[64px] items-center gap-3.5 px-4 py-3" key={field}>
                <dt className="flex min-w-0 flex-1 items-center gap-3.5 text-[15px] leading-snug font-medium">
                  <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-[12px] bg-[#24262e] text-white/65">
                    <Icon size={18} />
                  </span>
                  {label}
                </dt>
                <dd className="min-w-6 shrink-0 text-center text-[15px] font-medium text-white/55 tabular-nums">
                  {formatNumber.format(summary[field])}
                </dd>
              </div>
            ))}
          </dl>
        )}
      </State>
    </>
  );
}
