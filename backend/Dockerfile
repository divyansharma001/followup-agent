FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/srv/backend
WORKDIR /srv
COPY backend/requirements.txt backend/
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY invoices.csv playbook.json sample_replies.md ./
COPY db db
COPY evals evals
COPY backend backend
CMD ["python", "-m", "app.worker"]
