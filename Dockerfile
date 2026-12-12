FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY prometheus.yml /etc/prometheus/prometheus.yml
RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /etc/prometheus/scrape_configs /etc/prometheus/alert_configs \
    && mkdir -p /data \
    && chown -R appuser:appuser /app /etc/prometheus /data

USER appuser

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]