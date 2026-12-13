FROM docker.io/library/python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app
WORKDIR /app
COPY platform/runtime/requirements-runtime.txt /app/requirements-runtime.txt
RUN pip install --no-cache-dir -r /app/requirements-runtime.txt
COPY marketing_engine/ /app/marketing_engine/
COPY scripts/ /app/scripts/
COPY platform/jobs/scheduler.py /app/platform/jobs/scheduler.py
COPY platform/runtime/worker_api.py /app/worker_api.py
COPY platform/runtime/test_worker_api.py /app/test_worker_api.py
RUN chmod -R a+rX /app && chmod -R a-w /app
USER 65532:65532
CMD ["python", "-B", "/app/worker_api.py"]
