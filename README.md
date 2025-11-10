# 💸 Conterp Payable Sync

> Integração automatizada entre **Alterdata (Bimer)** e **Monday.com**, para sincronizar **Contas a Pagar**, **Reprogramações** e **lançamentos financeiros** — sem duplicidades e com total rastreabilidade.

---

## 🚀 Visão geral

O **Conterp Payable Sync** conecta o sistema financeiro **Bimer (Alterdata)** aos boards de **Monday.com**, automatizando todo o ciclo de **Contas a Pagar**, incluindo:

- Atualização de títulos e reprogramações  
- Deduplicação global entre boards  
- Limpeza de itens órfãos e inválidos  
- Decremento automático de “Dias Reprogramados”  

A automação opera com **regras idempotentes**, garantindo consistência, confiabilidade e execução sem retrabalho.

---

## 🧠 Principais recursos

- 🔄 **Sincronização automática** entre **Alterdata (Bimer)** → **Monday.com**  
- 🧠 **Deduplicação global** (mantém somente o registro válido em “Contas a Pagar”)  
- 🧾 **Enriquecimento de dados** de títulos via API do Bimer  
- 🧹 **Limpeza de dados órfãos e inválidos** a cada execução  
- ⏱️ **Decremento automático** da coluna “Dias Reprogramados”  
- 📊 **Progresso em tempo real** com `tqdm`  
- 🐳 **Execução isolada com Docker**  
- ⏰ **Agendamento automático via cron** (produção em AWS/EC2)  
- 🧩 **Arquitetura modular, extensível e idempotente**

---

## 🧩 Estrutura do projeto

### Itens na **raiz** do repositório

```
conterp-payable-sync/
├── .env.example          # Exemplo de variáveis de ambiente
├── .gitignore
├── Dockerfile            # Imagem base (python:3.12-slim)
├── docker-compose.yml    # Orquestra a execução do container
├── requirements.txt      # Dependências do projeto
├── README.md
├── logs/                 # Diretório de logs versionado no repositório
└── src/                  # Código-fonte principal
```

### Árvore do `src/`

```
src/
├── config/
│   └── settings.py            # Carrega .env e valida variáveis
├── core/
│   ├── bimer/                 # Módulos de integração Alterdata
│   ├── monday/                # Operações no Monday (GraphQL)
│   └── main.py                # Pipeline principal (fim-a-fim)
└── utils/
    └── helpers.py             # Funções auxiliares e utilitários
```

---

## ⚙️ Configuração

### 1) Clone o repositório
```bash
git clone git@github.com:Conterp/conterp-payable-sync.git
cd conterp-payable-sync
```

### 2) Configure o `.env`
Copie o exemplo:
```bash
cp .env.example .env
```

Preencha com suas credenciais e parâmetros de integração:

```env
# --- Bimer ---
ALTERDATA_USER=user_name
ALTERDATA_PASS=your_password
ALTERDATA_BASE_URL=https://XX...XXbimerapi.alterdata.cloud
BIMER_TIMEOUT_S=30

# --- Monday API ---
MONDAY_BASE_URL=https://api.monday.com/v2
MONDAY_API_TOKEN=ey...r1E

# --- Monday Boards/Groups ---
BOARD_CONTAS_A_PAGAR=10...81
GROUPS_CONTAS_JSON=["group_mk...wq","group_mk...h3","group_mk...p8g","group_mk...1k","group_mk...b1a","group_mk...eg2","group_mk...kgn"]

BOARD_REPROGRAMADOS=18...63
GROUPS_REPROGRAMADOS_JSON=["group_mk...wq"]

# --- Monday Columns (Contas) ---
MONDAY_COLS_JSON={"name":"name","dt_venc":"date_mk...eq","nome_pessoa":"text_mk...p5","nome_curto":"text_mk...09s","nr_titulo":"text_mk...f3","vl_titulo":"numeric_mk...4g","vl_desc":"numeric_mk...w2","vl_multa":"numeric_mk...g6","vl_juros":"numeric_mk...j4r","vl_liquido":"numeric_mk...eq","dt_realizacao":"date_mk...ca","status":"color_mk...ws","status_payment":"color_mk...a7","reprogramar_btn":"button_mk...vn","forma_pagto":"dropdown_mk...h1","centro_custo":"dropdown_mk...wy","dt_reprogramado":"date_mk...1m","obs":"text_mk...57","id_bimer":"text_mk...st","baixa_prioridade_btn":"button_mk...q0"}

# --- HTTP/Retry (opcional) ---
MAX_RETRIES=5
BACKOFF_FACTOR=1.5
```

> 💡 O `.env` já está no `.gitignore` e não deve ser versionado.

---

## 🧭 Execução

### 🔹 Local (desenvolvimento)
```bash
python src/main.py
```

### 🔹 Produção (AWS EC2)
Execute via **Docker Compose** ou **script automatizado (run.sh)**:

```bash
docker compose up --build
```

Logs serão salvos em:
```
/opt/automations/conterp-payable-sync/logs/
```

---

## 🧰 Exemplo de `run.sh.example`

```bash
#!/bin/bash
# Caminho base
cd /opt/automations/conterp-payable-sync

# Timezone Brasil
export TZ="America/Sao_Paulo"

# Nome do log (data/hora)
LOG_FILE="logs/cron_$(date '+%Y-%m-%d_%H-%M').log"

# Executa e salva log
/usr/bin/docker compose up --build --abort-on-container-exit > "$LOG_FILE" 2>&1

echo "📤 Enviando resumo do log para o n8n..."

docker run --rm   -v /opt/automations/conterp-payable-sync/logs:/app/logs   -v /opt/automations/conterp-payable-sync/src:/app   --env-file /opt/automations/conterp-payable-sync/.env   -e LOG_PATH="/app/logs/teste_envio.log"   -w /app python:3.12-slim /bin/bash -c   "pip install requests python-dotenv >/dev/null 2>&1 && python -m postprocess.send_log_to_n8n"

echo '✅ Log enviado com sucesso!'
```

---

## 💬 Exemplo de saída (log resumido)

```
1️⃣2️⃣ Executando deduplicação global...
✅ Movidos: 2 | ✅ Criados: 1 | ✅ Deletados: 4

1️⃣3️⃣ Excluindo órfãos...
✅ Excluídos: 3

🏁 Fluxo concluído com sucesso.
```

---

## ⏰ Agendamento (cron)

Exemplo de agenda na EC2:

```
# Segunda a sexta: 04:00, 10:30 e 19:00
0 4 * * 1-5 /opt/automations/conterp-payable-sync/run.sh
30 10 * * 1-5 /opt/automations/conterp-payable-sync/run.sh
0 19 * * 1-5 /opt/automations/conterp-payable-sync/run.sh

# Sábado: 10:30
30 10 * * 6 /opt/automations/conterp-payable-sync/run.sh
```

Cada execução gera um log nomeado por data/hora:
```
logs/cron_2025-10-13_04-00.log
```

---

## 🔒 Segurança

- Credenciais isoladas em `.env`  
- Requisições autenticadas com **retry/backoff automático**  
- Execução conteinerizada (Docker)  
- Ações idempotentes — sem recriar duplicados  
- Logs limpos e rastreáveis por execução  

---

## 🤝 Autor

**João Carser**  
📧 [joaocarser@gmail.com](mailto:joaocarser@gmail.com)  
🌐 [github.com/JoaoCarser](https://github.com/JoaoCarser)
