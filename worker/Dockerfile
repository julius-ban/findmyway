FROM python:3.13-slim
WORKDIR /app
# 스크린샷 OCR(한글). 링크를 못 읽을 때의 1순위 대체 경로라 기본 구성에 포함한다.
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-kor \
    && rm -rf /var/lib/apt/lists/*
COPY worker/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY worker/findmyway ./findmyway
COPY db/schema.sql /db/schema.sql
ENV SCHEMA_PATH=/db/schema.sql PYTHONUNBUFFERED=1
CMD ["python", "-m", "findmyway.main"]
