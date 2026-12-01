FROM python:3.13-slim
WORKDIR /app
COPY worker/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY worker/findmyway ./findmyway
COPY db/schema.sql /db/schema.sql
ENV SCHEMA_PATH=/db/schema.sql PYTHONUNBUFFERED=1
CMD ["python", "-m", "findmyway.main"]
