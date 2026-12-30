FROM python:3.14-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DB_PATH=/app/state/bot.db \
    SESSION_FILE=/app/state/.session.json

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY main.py ./
COPY app ./app
COPY tools ./tools

VOLUME ["/app/state"]
CMD ["python", "main.py"]
