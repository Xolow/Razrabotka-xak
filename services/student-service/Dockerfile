FROM python:3.12-slim
WORKDIR /app
COPY requirements.lock /tmp/requirements.lock
RUN pip install --no-cache-dir -r /tmp/requirements.lock
COPY common/club /app/club
COPY infrastructure/python/migrate.py /app/migrate.py
COPY infrastructure/python/env.py /app/env.py
COPY services/student-service /app
USER 10001:10001
CMD ["uvicorn", "student_service.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
