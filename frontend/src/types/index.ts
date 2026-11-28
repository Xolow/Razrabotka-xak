export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}
export interface Student {
  id: string;
  external_id: string | null;
  full_name: string;
  group_name: string;
  contact: string;
  archived: boolean;
}
export interface Event {
  id: string;
  external_id: string | null;
  title: string;
  event_datetime: string;
  location: string;
  capacity: number;
  organizer: string;
  occupied_places: number;
  available_places: number;
}
export interface Registration {
  id: string;
  external_id: string | null;
  student_id: string;
  event_id: string;
  student?: Pick<
    Student,
    "id" | "external_id" | "full_name" | "group_name"
  > | null;
  event?: Pick<Event, "id" | "external_id" | "title"> | null;
  status: string;
  registered_at: string | null;
  cancelled_at: string | null;
  attended_at: string | null;
}
export interface History {
  id: string;
  previous_status: string | null;
  new_status: string;
  changed_at: string | null;
  actor: string;
  reason?: string | null;
}
export interface Dashboard {
  students: number;
  events: number;
  active_registrations: number;
  attended: number;
  cancelled: number;
}
export interface Report extends Omit<Event, "available_places"> {
  available_places: number | null;
  active_registrations: number;
  attended: number;
  cancelled: number;
  occupancy_rate: number | null;
  attendance_rate: number | null;
  unconfirmed_attendance: number | null;
  no_show?: number | null;
  participants?: ReportParticipant[];
  unconfirmed_participants?: ReportParticipant[];
  no_show_participants?: ReportParticipant[];
}
export interface ReportParticipant {
  id: string;
  student_id: string;
  status: string;
  full_name?: string;
  group_name?: string;
}
export interface ImportJob {
  id: string;
  filename?: string;
  file_name?: string;
  file_type: string;
  status: string;
  total_rows?: number;
  processed_rows?: number;
  imported_rows?: number;
  duplicate_rows?: number;
  failure_reason?: string | null;
  error_count?: number;
  [key: string]: unknown;
}

export interface ImportError {
  row_number: number;
  external_id: string | null;
  code: string;
  message: string;
  conflicting_external_id: string | null;
}
export interface ImportPreview {
  file_type: string;
  total_rows: number;
  valid_rows: number;
  duplicate_rows: number;
  error_count: number;
  errors: ImportError[];
  rows: {
    row_number: number;
    external_id: string | null;
    status: string;
    values: Record<string, string | number> | null;
  }[];
}
