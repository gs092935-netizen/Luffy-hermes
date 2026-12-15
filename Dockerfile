FROM python:3.11-slim
WORKDIR /app
COPY bot.py /app/bot.py
CMD ["python3", "-u", "/app/bot.py"]
