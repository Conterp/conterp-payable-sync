# 💸 Conterp Payable Sync

> Integração automatizada entre **Alterdata (Bimer)** e **Monday.com**, para sincronizar **Contas a Pagar**, incluindo atualizações de **Datas de Vencimento Original** e **Datas de Vencimento Programado**, sem duplicidades, com proteção para títulos legados e rastreabilidade.

---

## 🚀 Visão geral

O **Conterp Payable Sync** conecta o sistema financeiro **Bimer (Alterdata)** ao board de **Contas a Pagar no Monday.com**, automatizando o ciclo de **Contas a Pagar**, incluindo:

- Atualização de títulos e **datas de vencimento programado**  
- Deduplicação de registros dentro do board **[Py] Contas a Pagar**  
- Limpeza de itens órfãos e inválidos  
- Comparação e **sincronização das datas de vencimento programado e datas de vencimento original** entre Bimer e Monday  
- **Proteção das datas de vencimento original de títulos legados**, usando um dicionário local de configuração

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
  - Se a data no Monday estiver diferente da data no Bimer para aquele pagamento, a automação considera o **Bimer como fonte da verdade** para **vencimento programado** e atualiza o Monday com a data do Bimer.  
- 🛡️ **Proteção de Datas de Vencimento Original para títulos legados**  
  - Para um conjunto de pagamentos específicos, a **Dt. venc. Original no Monday é sempre lida de um dicionário local** (configuração) e **não é sobrescrita pelo Bimer**, mesmo que a `DataReferencia` mude.  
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
   - Quando encontra diferenças, registra isso em um `DataFrame` de diferenças e segue para o passo de sincronização.

2. **Sincroniza as datas (Bimer → Monday)**  
   - Para cada pagamento com divergência de data, o Bimer é tratado como **fonte de verdade para a data de vencimento programado**.  
   - O item desatualizado no Monday é removido e recriado com base nos dados do Bimer, **respeitando a regra especial de proteção da data de vencimento original para títulos legados**.

### Importante: “Dt. venc. Original” x “Data de Referência” no Bimer

No Monday, a coluna **“Dt. venc. Original”** é alimentada a partir do campo **`DataReferencia`** da API do Bimer, com a seguinte regra:

- A API **não expõe diretamente** o mesmo campo de “Data de Vencimento Original” que o financeiro vê na interface.  
- O que temos via API é a **`DataReferencia`**, e é esse campo que a automação usa como **base para o vencimento original**, **para títulos novos**.

Isso significa:

- Para **novos pagamentos** (não protegidos):
  - A automação considera **`DataReferencia` (Bimer)** como **Dt. venc. Original (Monday)**.  
  - A equipe financeira deve manter a **Data de Referência = Data de Vencimento Original** no Bimer para que o Monday reflita corretamente essa data.

---

## 🛡️ Proteção de “Dt. venc. Original” para títulos legados

Para títulos que **já existiam antes da nova regra** (por exemplo, ~1600 contas a pagar que foram ajustadas manualmente no Monday), a automação implementa um mecanismo de proteção:

- Existe um arquivo de configuração local:

  ```text
  src/config/original_due_dates.py
  ```

- Nele, há um dicionário no formato:

  ```python
  ORIGINAL_DUE_DATES: dict[str, str] = {
      "ID_BIMER_1": "2024-05-10",
      "ID_BIMER_2": "2024-06-15",
      # ...
  }
  ```

### Como funciona para esses IDs protegidos

Para cada pagamento cujo **ID do Bimer** está em `ORIGINAL_DUE_DATES`:

1. **Comparação de datas**  
   - A automação ainda compara datas Bimer x Monday, mas:
     - Para IDs protegidos, **diferença apenas na data original não dispara sincronização**.  
     - Somente quando a **data de vencimento programado** divergir (Bimer x Monday) o pagamento entra na fila de sincronização.

2. **Sincronização (delete + recriação)**  
   - Se a data de vencimento programado mudou no Bimer:
     - O item antigo no Monday é deletado.
     - Os dados são enriquecidos via API do Bimer.
     - **Antes de recriar o item**, a automação:
       - Substitui a coluna **“Dt. venc. Original”** pelo valor que está em `ORIGINAL_DUE_DATES[ID_BIMER]`  
         (ou seja, a data de vencimento original “congelada” que veio da planilha e foi revisada pelo financeiro).
   - Resultado:
     - **Dt. venc. Original**: fica sempre igual ao que está no dicionário/local (não é sobrescrita pela `DataReferencia` do Bimer).  
     - **Dt. venc. Programado**: segue sendo atualizado conforme o Bimer (prorrogações, reprogramações, etc.).  
     - Demais campos (valor, nome, centro de custo, etc.) são atualizados normalmente com base na API.

> ✅ Resumo prático:  
> - Para **títulos novos**: Bimer (via `DataReferencia` e `DataVencimento`) é a fonte da verdade.  
> - Para **títulos legados mapeados no dicionário**:  
>   - **Vencimento programado** continua vindo do Bimer.  
>   - **Vencimento original** vem **sempre** do arquivo `original_due_dates.py` e é protegido.

> 🔒 Observação:  
> `src/config/original_due_dates.py` **não é versionado no Git** (está no `.gitignore`).  
> Ele deve ser gerenciado localmente/na infraestrutura de produção, com base em planilhas fornecidas pelo financeiro.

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

*(exemplo simplificado — apenas os principais módulos)*

```bash
src/
├── config/
│   ├── settings.py              # Carrega .env e valida variáveis
│   └── original_due_dates.py    # Datas de vencimento original protegidas (NÃO versionado)
├── core/
│   ├── bimer/                   # Módulos de integração Alterdata (Bimer)
│   ├── monday/                  # Operações no Monday (GraphQL, leitura, criação, sync de datas)
│   └── main.py                  # Pipeline principal (fim-a-fim)
└── utils/
    └── helpers.py               # Funções auxiliares e utilitários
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
MONDAY_API_TOKEN=ey...y63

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
# Domingo a sexta: 10:20 e 20:00
0 20 * * 0-5 /opt/automations/conterp-payable-sync/run.sh
20 10 * * 0-5 /opt/automations/conterp-payable-sync/run.sh
```

Cada execução gera um log nomeado por data/hora:

```text
logs/cron_2025-10-13_10-20.log
```

---

## 🔒 Segurança

- Credenciais isoladas em `.env`  
- Arquivo **`src/config/original_due_dates.py`** contém dados sensíveis (IDs + datas de vencimento original) e **não é versionado no Git**  
- Requisições autenticadas com **retry/backoff automático**  
- Execução conteinerizada (Docker)  
- Ações idempotentes — sem recriar duplicados desnecessariamente  
- Logs limpos e rastreáveis por execução  

---

## 🤝 Autor

**João Carser**  
📧 [joaocarser@gmail.com](mailto:joaocarser@gmail.com)  
🌐 [github.com/JoaoCarser](https://github.com/JoaoCarser)
