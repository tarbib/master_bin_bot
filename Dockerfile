FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 \
    TZ=Europe/Paris

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY bin_bot.py schedules.json ./

VOLUME /app/data
CMD ["python", "bin_bot.py"]
