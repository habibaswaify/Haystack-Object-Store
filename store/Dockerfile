FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 STORE_DATA_DIR=/data STORE_PORT=8000
COPY __init__.py app.py volume.py index.py compaction.py metrics.py /app/store/
EXPOSE 8000
CMD ["python", "-m", "store.app"]
