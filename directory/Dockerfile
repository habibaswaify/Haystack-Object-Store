FROM python:3.11-slim

WORKDIR /app

# Copy requirements from inside the directory folder
COPY directory/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy all project files into the container
COPY . .

EXPOSE 8000

CMD ["uvicorn", "directory.app:app", "--host", "0.0.0.0", "--port", "8000"]