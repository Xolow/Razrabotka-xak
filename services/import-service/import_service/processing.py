import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import quote

import httpx

from .workbook import FileType, Issue, Row, canon_text

MESSAGES = {
    "DUPLICATE_REGISTRATION": "У студента уже есть действующая регистрация на это мероприятие",
    "EVENT_FULL": "Свободных мест нет",
    "ATTENDANCE_CLOSED": "Учёт посещаемости мероприятия закрыт",
    "STUDENT_NOT_FOUND": "Студент не найден. Сначала импортируйте студентов",
    "EVENT_NOT_FOUND": "Мероприятие не найдено. Сначала импортируйте мероприятия",
    "EXTERNAL_ID_CONFLICT": "Запись с этим идентификатором уже существует с другими данными",
    "REFERENCE_MISMATCH": "Значение не совпадает с данными справочника",
    "VALIDATION_ERROR": "Связанный сервис отклонил данные строки",
}
IMPORT_PATHS = {
    "students": "/internal/students/import",
    "events": "/internal/events/import",
    "registrations": "/internal/registrations/import",
}
TIMESTAMPS = {"event_datetime", "registered_at", "cancelled_at", "attended_at"}


class UpstreamUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class RowResult:
    status: str
    issue: Issue | None = None


def rejected(
    row: Row, code: str, conflict: str | None = None, message: str | None = None
) -> RowResult:
    return RowResult(
        "error", Issue(row.number, row.external_id, code, message or MESSAGES[code], conflict)
    )


def equivalent(payload: dict, saved: dict) -> bool:
    if "import_fingerprint" in saved:
        if saved["import_fingerprint"] is None:
            return False
        fields = {**payload}
        if "student_id" in payload:
            for field in ("registered_at", "cancelled_at", "attended_at"):
                fields.setdefault(field, None)
        for field in TIMESTAMPS & fields.keys():
            if fields[field] is not None:
                utc = datetime.fromisoformat(fields[field]).astimezone(UTC)
                fields[field] = utc.isoformat().replace("+00:00", "Z")
        encoded = json.dumps(
            fields, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode()
        return hashlib.sha256(encoded).hexdigest() == saved["import_fingerprint"]
    for field in set(payload) | (TIMESTAMPS & saved.keys()):
        expected, actual = payload.get(field), saved.get(field)
        if field in TIMESTAMPS and expected and actual:
            if datetime.fromisoformat(expected) != datetime.fromisoformat(actual):
                return False
        elif expected != actual:
            return False
    return True


class SourceAPI:
    def __init__(self, client: httpx.AsyncClient, student_url: str, event_url: str):
        self.client = client
        self.student_url = student_url.rstrip("/")
        self.event_url = event_url.rstrip("/")
        self.references: dict[tuple[str, str], dict | None] = {}

    async def request(self, method, url, **kwargs):
        try:
            response = await self.client.request(method, url, **kwargs)
        except httpx.RequestError as exc:
            raise UpstreamUnavailable("Связанный сервис временно недоступен") from exc
        if response.status_code >= 500 or response.status_code in {401, 403, 429}:
            raise UpstreamUnavailable("Связанный сервис временно недоступен")
        return response

    @staticmethod
    def json(response):
        try:
            payload = response.json()
            if isinstance(payload, dict):
                return payload
        except ValueError:
            pass
        raise UpstreamUnavailable("Связанный сервис вернул неверный формат")

    async def by_external(self, kind, external_id) -> dict | None:
        key = (kind, external_id)
        if key not in self.references:
            if kind == "students":
                base_url = self.student_url
            else:
                base_url = self.event_url
            suffix = quote(external_id, safe="")
            if suffix in {".", ".."}:
                suffix = suffix.replace(".", "%2E")
            response = await self.request("GET", f"{base_url}/internal/{kind}/by-external/{suffix}")
            if response.status_code not in {200, 404}:
                raise UpstreamUnavailable("Связанный сервис отклонил проверку справочника")
            self.references[key] = self.json(response) if response.status_code == 200 else None
        return self.references[key]

    async def registration_snapshot(self, event_id) -> list[dict]:
        offset = 0
        items = []
        while True:
            response = await self.request(
                "GET",
                f"{self.event_url}/internal/events/{event_id}/registrations",
                params={"limit": 200, "offset": offset},
            )
            if response.status_code != 200:
                raise UpstreamUnavailable("Не удалось проверить список регистраций")
            page = self.json(response)
            items.extend(page["items"])
            offset += len(page["items"])
            if not page["items"] or offset >= page["total"]:
                return items

    async def import_row(self, kind, row, payload, job_id) -> RowResult:
        base_url = self.student_url if kind == "students" else self.event_url
        response = await self.request(
            "POST",
            base_url + IMPORT_PATHS[kind],
            json=payload,
            headers={"Idempotency-Key": f"{job_id}:{row.number}"},
        )
        if response.status_code in {200, 201}:
            created = (
                response.status_code == 201 or response.headers.get("X-Import-Recovered") == "1"
            )
            return RowResult("valid" if created else "duplicate")
        error = self.json(response).get("error", {})
        code = error.get("code")
        if response.status_code not in {400, 404, 409, 422}:
            raise UpstreamUnavailable("Связанный сервис отклонил запрос импорта")
        if code not in MESSAGES:
            code = "VALIDATION_ERROR"
        details = error.get("details")
        conflict = details.get("conflicting_external_id") if isinstance(details, dict) else None
        return rejected(row, code, conflict)


async def payload_for(
    api: SourceAPI, kind: FileType, row: Row
) -> tuple[dict | None, RowResult | None]:
    if row.issue is not None:
        return None, RowResult("error", row.issue)
    assert row.values is not None
    data = row.values.copy()
    if kind != "registrations":
        return data, None
    student = await api.by_external("students", data.pop("student_external_id"))
    if student is None:
        return None, rejected(row, "STUDENT_NOT_FOUND")
    event = await api.by_external("events", data.pop("event_external_id"))
    if event is None:
        return None, rejected(row, "EVENT_NOT_FOUND")

    name = data.pop("student_full_name", None)
    if name is not None and canon_text(name) != canon_text(student["full_name"]):
        return None, rejected(
            row, "REFERENCE_MISMATCH", message="ФИО не совпадает с карточкой студента"
        )
    title = data.pop("event_title", None)
    if title is not None and canon_text(title) != canon_text(event["title"]):
        return None, rejected(
            row, "REFERENCE_MISMATCH", message="Название не совпадает с карточкой мероприятия"
        )
    return {**data, "student_id": student["id"], "event_id": event["id"]}, None


class Preview:
    def __init__(self, api: SourceAPI, kind: FileType):
        self.api = api
        self.kind = kind
        self.accepted: dict[str, dict] = {}
        self.events: dict[str, EventSnapshot] = {}

    async def evaluate(self, row: Row) -> RowResult:
        data, error = await payload_for(self.api, self.kind, row)
        if error is not None:
            return error
        assert data is not None
        if self.kind == "registrations":
            return await self._registration(row, data)
        existing = self.accepted.get(data["external_id"])
        if existing is None:
            existing = await self.api.by_external(self.kind, data["external_id"])
        if existing is not None:
            return self._existing(row, data, existing)
        self.accepted[data["external_id"]] = data
        return RowResult("valid")

    @staticmethod
    def _existing(row: Row, data: dict, existing: dict) -> RowResult:
        if equivalent(data, existing):
            return RowResult("duplicate")
        return rejected(row, "EXTERNAL_ID_CONFLICT", existing["external_id"])

    async def _registration(self, row: Row, data: dict) -> RowResult:
        registration_id = data["external_id"]
        if registration_id in self.accepted:
            return self._existing(row, data, self.accepted[registration_id])
        saved = await self.api.by_external("registrations", registration_id)
        if saved is not None:
            return self._existing(row, data, saved)
        event = await self.api.by_external("events", row.values["event_external_id"])
        if event.get("attendance_closed_at") is not None:
            return rejected(row, "ATTENDANCE_CLOSED")
        if data["status"] == "CANCELLED":
            self.accepted[registration_id] = data
            return RowResult("valid")
        event_id = data["event_id"]
        if event_id not in self.events:
            items = await self.api.registration_snapshot(event_id)
            active = {
                item["student_id"]: item["external_id"]
                for item in items
                if item["status"] != "CANCELLED"
            }
            self.events[event_id] = EventSnapshot(event["capacity"], active)
        snapshot = self.events[event_id]
        if data["student_id"] in snapshot.active:
            return rejected(row, "DUPLICATE_REGISTRATION", snapshot.active[data["student_id"]])
        if len(snapshot.active) >= snapshot.capacity:
            return rejected(row, "EVENT_FULL")
        snapshot.active[data["student_id"]] = registration_id
        self.accepted[registration_id] = data
        return RowResult("valid")


@dataclass
class EventSnapshot:
    capacity: int
    active: dict[str, str | None]
