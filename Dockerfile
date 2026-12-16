FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
COPY bot.py /app/bot.py
COPY lumis_core /app/lumis_core
COPY lumis_ui /app/lumis_ui
CMD ["python3", "-u", "/app/bot.py"]
