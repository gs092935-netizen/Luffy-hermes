#!/bin/bash
set -e

mkdir -p /opt/data /tmp/health
echo "Luffy Hermes is alive!" > /tmp/health/index.html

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
EOF

PY=$(command -v python3 || echo /opt/hermes/.venv/bin/python3)
"$PY" -m http.server "${PORT:-10000}" --bind 0.0.0.0 --directory /tmp/health >/dev/null 2>&1 &

HERMES_BIN=$(command -v hermes || echo /opt/hermes/.venv/bin/hermes)
exec "$HERMES_BIN" gateway run
