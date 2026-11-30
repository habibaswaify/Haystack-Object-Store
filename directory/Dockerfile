FROM python:3.11-slim

WORKDIR /app

# Copy requirements
COPY directory/requirements.txt .

# Install dependencies
RUN pip install --no-cache-dir -r requirements.txt

# Copy Directory package
COPY directory/ ./directory/

# Copy image processing package
COPY image_processing/ ./image_processing/

# Expose API port
EXPOSE 8000

# Start FastAPI
CMD ["uvicorn", "directory.app:app", "--host", "0.0.0.0", "--port", "8000"]
