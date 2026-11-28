const registrationStatuses: Record<string, string> = {
  REGISTERED: "Зарегистрирован",
  ATTENDED: "Посетил",
  CANCELLED: "Отменён",
};
const importStatuses: Record<string, string> = {
  pending: "Ожидает обработки",
  running: "Обрабатывается",
  completed: "Завершён",
  failed: "Ошибка",
  valid: "Корректная строка",
  duplicate: "Дубликат",
  error: "Ошибка",
};
const importTypes: Record<string, string> = {
  students: "Студенты",
  events: "Мероприятия",
  registrations: "Заявки",
};
export const registrationStatus = (value: string) =>
  registrationStatuses[value] ?? value;
export const importStatus = (value: string) => importStatuses[value] ?? value;
export const importType = (value: string) => importTypes[value] ?? value;
