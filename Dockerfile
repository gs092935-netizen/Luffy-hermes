FROM python:3.11-slim
WORKDIR /app
RUN pip install --no-cache-dir "daytona[v0-sdk]>=2,<3" edge-tts
COPY bot.py /app/bot.py
COPY lumis_core /app/lumis_core
COPY requirements.txt /app/requirements.txt
CMD ["python3", "-u", "/app/bot.py"]
