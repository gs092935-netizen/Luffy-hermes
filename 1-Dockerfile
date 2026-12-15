FROM python:3.11-slim
WORKDIR /app
RUN pip install --no-cache-dir daytona
COPY bot.py /app/bot.py
CMD ["python3", "-u", "/app/bot.py"]
