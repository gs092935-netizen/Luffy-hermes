#!/bin/bash
export MALLOC_ARENA_MAX=2
export PYTHONUNBUFFERED=1
export PYTHONDONTWRITEBYTECODE=1

mkdir -p /opt/data /tmp/health
echo "OK" > /tmp/health/index.html

cat > /opt/data/.env <<EOF
OPENAI_API_KEY=${NVIDIA_API_KEY}
OPENAI_BASE_URL=https://integrate.api.nvidia.com/v1
GROQ_API_KEY=${GROQ_API_KEY}
TELEGRAM_BOT_TOKEN=${TELEGRAM_BOT_TOKEN}
TELEGRAM_ALLOWED_USERS=${TELEGRAM_ALLOWED_USERS}
EOF

cat > /opt/data/config.yaml <<EOF
model:
  default: nvidia/nemotron-3.5-super-vl-120b-a12b
  provider: custom
  base_url: https://integrate.api.nvidia.com/v1
terminal:
  backend: local
platforms:
  telegram:
    enabled: true
  discord:
    enabled: false
  slack:
    enabled: false
  whatsapp:
    enabled: false
  signal:
    enabled: false
  matrix:
    enabled: false
  teams:
    enabled: false
  feishu:
    enabled: false
  dingtalk:
    enabled: false
  wecom:
    enabled: false
  mattermost:
    enabled: false
  irc:
    enabled: false
  sms:
    enabled: false
EOF

if command -v nc >/dev/null 2>&1; then
  (while true; do printf 'HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nOK' | nc -l -p "${PORT:-10000}" -q 1 >/dev/null 2>&1 || sleep 1; done) &
else
  PY=$(command -v python3 || echo /opt/hermes/.venv/bin/python3)
  "$PY" -u -c "import http.server,os; http.server.HTTPServer(('0.0.0.0',int(os.environ.get('PORT',10000))),http.server.SimpleHTTPRequestHandler).serve_forever()" >/dev/null 2>&1 &
fi

HERMES_BIN=$(command -v hermes || echo /opt/hermes/.venv/bin/hermes)
"$HERMES_BIN" gateway run
echo "HERMES EXITED WITH CODE: $?"
sleep 30
