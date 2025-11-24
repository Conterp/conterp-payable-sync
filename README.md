# 💸 Conterp Payable Sync

> Integração automatizada entre **Alterdata (Bimer)** e **Monday.com**, para sincronizar **Contas a Pagar**, incluindo atualizações de Datas de Vencimento Original e Datas de Vencimento Programado, sem duplicidades e com rastreabilidade.

---

## 🚀 Visão geral

O **Conterp Payable Sync** conecta o sistema financeiro **Bimer (Alterdata)** ao board de **Contas a Pagar no Monday.com**, automatizando o ciclo de **Contas a Pagar**, incluindo:

- Atualização de títulos e **datas de vencimento programado**  
- Deduplicação de registros dentro do board **[Py] Contas a Pagar**  
- Limpeza de itens órfãos e inválidos  
- Comparação e **sincronização das datas de vencimento programado e datas de vencimento original** entre Bimer e Monday  

> 🔎 O antigo board de **Pagamentos Reprogramados** foi descontinuado.  
> Não há mais decremento automático de “Dias Reprogramados” nem uso desse board na automação.

A automação opera com **regras idempotentes**, garantindo consistência, confiabilidade e execução sem retrabalho.

---

## 🧠 Principais recursos

- 🔄 **Sincronização automática** entre **Alterdata (Bimer)** → **Monday.com**  
- 📦 **Enriquecimento de dados** de títulos via API do Bimer  
- 🧹 **Limpeza de dados órfãos e inválidos** a cada execução  
- 🧠 **Deduplicação de itens** dentro do board **Contas a Pagar**  
- 📅 **Comparação e sincronização de Datas de Vencimento Programado**  
  - Se a data no Monday estiver diferente da data no Bimer para aquele pagamento, a automação considera o **Bimer como fonte da verdade** e atualiza o Monday com a data do Bimer.  
- 📊 **Progresso em tempo real** com `tqdm`  
- 🐳 **Execução isolada com Docker**  
- ⏰ **Agendamento automático via cron** (produção em AWS/EC2)  
- 🧩 **Arquitetura modular, extensível e idempotente**

---

## 📅 Como funcionam as datas de vencimento

A automação faz **duas coisas importantes** em relação às datas:

1. **Compara datas Bimer x Monday**  
   - Lê as datas de vencimento no Bimer (via API).  
   - Lê as datas correspondentes no Monday.  
   - Quando encontra diferenças, registra isso e segue para o passo de sincronização.

2. **Sincroniza as datas (Bimer → Monday)**  
   - Para cada pagamento com divergência de data, o Bimer é tratado como **fonte de verdade**.  
   - A data que está no Bimer é aplicada no Monday (o item desatualizado é ajustado de acordo com a lógica da automação, por exemplo, recriação com a data correta).

### Importante: “Dt. venc. Original” x “Data de Referência” no Bimer

No Monday, a coluna **“Dt. venc. Original”** está sendo preenchida a partir do campo **`DataReferencia`** da API do Bimer, porque:

- A API **não expõe** diretamente o mesmo campo de “Data de Vencimento Original” que o financeiro vê na interface.  
- O que temos via API é a **`DataReferencia`**, e é esse campo que a automação usa.

Isso significa:

- Se o financeiro quer que o **“Dt. venc. Original” no Monday** reflita a **data de vencimento original do Bimer**, é importante que a equipe:
  - **Mantenha a `DataReferencia` igual à data de vencimento original** no Bimer.  
- Se a `DataReferencia` estiver diferente da data de vencimento original no Bimer, a automação **vai usar a `DataReferencia` do mesmo jeito**, porque é o único campo disponível na API.

> ✅ Resumo prático:  
> A equipe financeira deve manter a **Data de Referência** no Bimer **igual** à **Data de Vencimento Original**, se quiser que o Monday mostre corretamente essa data.  

---

## 🧩 Estrutura do projeto

### Itens na **raiz** do repositório

```bash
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

```bash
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

# (❌ não existe mais BOARD_REPROGRAMADOS nem GROUPS_REPROGRAMADOS_JSON)

# --- Monday Columns (Contas) ---
MONDAY_COLS_JSON={
  "name":"name",
  "dt_venc":"date_mk...eq",
  "nome_pessoa":"text_mk...p5",
  "nome_curto":"text_mk...09s",
  "nr_titulo":"text_mk...f3",
  "vl_titulo":"numeric_mk...4g",
  "vl_desc":"numeric_mk...w2",
  "vl_multa":"numeric_mk...g6",
  "vl_juros":"numeric_mk...j4r",
  "vl_liquido":"numeric_mk...eq",
  "dt_realizacao":"date_mk...ca",
  "status":"color_mk...ws",
  "status_payment":"color_mk...a7",
  "reprogramar_btn":"button_mk...vn",
  "forma_pagto":"dropdown_mk...h1",
  "centro_custo":"dropdown_mk...wy",
  "dt_reprogramado":"date_mk...1m",
  "obs":"text_mk...57",
  "id_bimer":"text_mk...st",
  "baixa_prioridade_btn":"button_mk...q0"
}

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

Execute via **Docker Compose** ou script automatizado (`run.sh`):

```bash
docker compose up --build
```

Logs serão salvos em:

```bash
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

```text
1️⃣2️⃣ Executando deduplicação no board Contas a Pagar...
🔎 IDs duplicados únicos (global): 0
✅ Movidos: 0 | ❌ Deletados: 0

1️⃣3️⃣ Excluindo Orfãos do Monday...
🎯 Board(s) alvo para exclusão de órfãos: [Py] Contas a Pagar
🔎 IDs do Bimer (vivos): 1200
🔎 Itens nos boards-alvo: 1200
❗ Itens órfãos (a excluir): 0
ℹ️ Nenhum órfão encontrado com os critérios atuais.
✅ Excluídos: 0
```

---

## ⏰ Agendamento (cron)

Agendamento atual na EC2:

```text
# Domingo a sexta: 20:00
0 20 * * 0-5 /opt/automations/conterp-payable-sync/run.sh
```

Cada execução gera um log nomeado por data/hora:

```text
logs/cron_2025-10-13_20-00.log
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
