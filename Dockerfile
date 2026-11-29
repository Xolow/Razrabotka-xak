FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.lock .
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --disable-pip-version-check --retries 8 --timeout 30 -r requirements.lock
RUN groupadd --system app && useradd --system --gid app app
COPY --chown=app:app price_control ./price_control
COPY --chown=app:app scripts/generate_data.py ./scripts/generate_data.py
USER app
EXPOSE 8080
CMD ["python", "-m", "uvicorn", "price_control.main:app", "--host", "0.0.0.0", "--port", "8080"]
