import pytest
from pydantic import ValidationError
from student_service.schemas import StudentCreate, StudentImport, StudentUpdate


def test_student_contact_accepts_phone_or_messenger_handle():
    for contact in ("+7 000 000 00 00", "@club_test"):
        row = StudentCreate(full_name=" Тестовый участник ", group_name=" Г-01 ", contact=contact)
        assert row.contact == contact
        assert row.full_name == "Тестовый участник"
        assert row.group_name == "Г-01"


def test_import_requires_source_identifier():
    with pytest.raises(ValidationError):
        StudentImport(full_name="Тестовый участник", group_name="Г-01", contact="@club_test")


def test_update_validates_explicit_null_and_preserves_optional_fields():
    with pytest.raises(ValidationError):
        StudentUpdate.model_validate({"group_name": None})
    assert StudentUpdate(archived=True).model_dump(exclude_unset=True) == {"archived": True}
