FROM python:3.12-slim
WORKDIR /app
COPY frontend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY frontend/ .
COPY image_processing/ ./image_processing/
EXPOSE 8000
# prometheus counters live in process memory, so several workers would make /metrics return random partial counts
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]