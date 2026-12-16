FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
COPY bot.py /app/bot.py
COPY app.html /app/app.html
COPY design_*.html /app/
COPY LUMIS_DESIGN_SYSTEM.md /app/LUMIS_DESIGN_SYSTEM.md
COPY mascot-64.png /app/mascot-64.png
COPY manifest.json /app/manifest.json
COPY icon-192.png /app/icon-192.png
COPY icon-512.png /app/icon-512.png
COPY apple-touch-icon.png /app/apple-touch-icon.png
COPY lumis_core /app/lumis_core
COPY lumis_ui /app/lumis_ui
COPY static /app/static
CMD ["python3", "-u", "/app/bot.py"]
