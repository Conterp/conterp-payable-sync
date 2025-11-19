#!/bin/bash
# Caminho base da automação
# cd /opt/automations/conterp-payable-sync # PARA RODAR EM PRODUÇÃO (AWS)
cd /workspaces/conterp-payable-sync   # PARA RODAR NO CODESPACES

# Define timezone manualmente (Brasil)
export TZ="America/Sao_Paulo"

# Gera nome do log com data/hora atual
# LOG_FILE="logs/cron_$(date '+%Y-%m-%d_%H-%M').log" # PARA RODAR EM PRODUÇÃO (AWS)
LOG_FILE="logs/cron_$(date '+%Y-%m-%d_%H-%M').log"  # PARA RODAR NO CODESPACES

# Executa a automação e salva o log
/usr/bin/docker compose up --build --abort-on-container-exit > "$LOG_FILE" 2>&1
EXIT_CODE=$?

# Garante que tudo foi gravado em disco
# sync
# sleep 3

# Só envia o log se o container principal terminou corretamente
# if [ $EXIT_CODE -eq 0 ]; then
#   echo "📤 Enviando resumo do log para o n8n..."
#   /usr/bin/docker run --rm \
#     -v /opt/automations/conterp-paid-sync/logs:/app/logs \
#     -v /opt/automations/conterp-paid-sync/src:/app \
#     --env-file /opt/automations/conterp-paid-sync/.env \
#     -e LOG_PATH="/app/$LOG_FILE" \
#     -w /app \
#     python:3.12-slim \
#     /bin/bash -c "pip install requests python-dotenv >/dev/null 2>&1 && python -m postprocess.send_log_to_n8n"
#   echo "✅ Log enviado com sucesso!"
# else
#   echo "⚠️ A automação falhou (exit code $EXIT_CODE). Log não enviado ao n8n."
# fi