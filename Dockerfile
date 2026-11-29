FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.lock .
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --disable-pip-version-check --retries 8 --timeout 30 -r requirements.lock
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --home /app --shell /usr/sbin/nologin app \
    && groupadd --system --gid 10002 analysis \
    && useradd --system --uid 10002 --gid analysis --home /app --shell /usr/sbin/nologin analysis
COPY --chown=app:app price_control ./price_control
COPY --chown=app:app scripts/generate_data.py scripts/profiles.py scripts/large_profile.py ./scripts/
COPY --chown=app:app tests/fixtures/case_min ./tests/fixtures/case_min
COPY --chown=app:app alembic.ini ./alembic.ini
COPY --chown=app:app alembic ./alembic
USER app
EXPOSE 8080 50051
CMD ["python", "-m", "uvicorn", "price_control.main:app", "--host", "0.0.0.0", "--port", "8080"]
