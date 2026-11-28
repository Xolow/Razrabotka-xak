"use client";
import { dashboard } from "@/api/analytics";
import { useLoad, State } from "@/components/common";
export default function Dashboard() {
  const s = useLoad(dashboard, []);
  return (
    <>
      <h1>Главная</h1>
      <State {...s}>
        {s.data && (
          <dl>
            <dt>Студенты</dt>
            <dd>{s.data.students}</dd>
            <dt>Мероприятия</dt>
            <dd>{s.data.events}</dd>
            <dt>Действующие регистрации</dt>
            <dd>{s.data.active_registrations}</dd>
            <dt>Посещения</dt>
            <dd>{s.data.attended}</dd>
            <dt>Отмены</dt>
            <dd>{s.data.cancelled}</dd>
          </dl>
        )}
      </State>
    </>
  );
}
