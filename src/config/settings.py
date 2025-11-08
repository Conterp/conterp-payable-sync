# src/config/settings.py
import os
import json
from typing import Any, Dict, List, Optional, Tuple
from dotenv import load_dotenv

# Carrega as variáveis do .env (na raiz do projeto)
load_dotenv()

# ===========================
# 🔐 Configurações Bimer
# ===========================
ALTERDATA_USER: Optional[str]     = os.getenv("ALTERDATA_USER")
ALTERDATA_PASS: Optional[str]     = os.getenv("ALTERDATA_PASS")
ALTERDATA_BASE_URL: Optional[str] = os.getenv("ALTERDATA_BASE_URL")
BIMER_TIMEOUT_S: int              = int(os.getenv("BIMER_TIMEOUT_S", "30"))

# ===========================
# 🔐 Configurações Monday API
# ===========================
MONDAY_BASE_URL: str              = os.getenv("MONDAY_BASE_URL", "")
MONDAY_API_TOKEN: Optional[str]   = os.getenv("MONDAY_API_TOKEN")

# ===========================
# 🗂️ Boards / Groups
# ===========================
def _json_load(env_value: Optional[str], name: str) -> Any:
    """
    Carrega JSON vindo do .env (string) com erro amigável.
    Retorna None se vazio. Lança ValueError se inválido.
    """
    if env_value is None or str(env_value).strip() == "":
        return None
    try:
        return json.loads(env_value)
    except json.JSONDecodeError as e:
        raise ValueError(f"Variável {name} contém JSON inválido: {e}") from e

# Boards (inteiros)
BOARD_CONTAS_A_PAGAR: Optional[int] = (
    int(os.getenv("BOARD_CONTAS_A_PAGAR")) if os.getenv("BOARD_CONTAS_A_PAGAR") else None
)
BOARD_REPROGRAMADOS: Optional[int] = (
    int(os.getenv("BOARD_REPROGRAMADOS")) if os.getenv("BOARD_REPROGRAMADOS") else None
)

# Groups (arrays JSON)
GROUPS_CONTAS_JSON: List[str] = _json_load(os.getenv("GROUPS_CONTAS_JSON"), "GROUPS_CONTAS_JSON") or []
GROUPS_REPROGRAMADOS_JSON: List[str] = _json_load(os.getenv("GROUPS_REPROGRAMADOS_JSON"), "GROUPS_REPROGRAMADOS_JSON") or []

# ===========================
# 🧩 Monday Columns (Contas)
# ===========================
# Ex.: {"name":"name","dt_venc":"date_...","id_bimer":"text_..."}
MONDAY_COLS_JSON: Dict[str, str] = _json_load(os.getenv("MONDAY_COLS_JSON"), "MONDAY_COLS_JSON") or {}

# ===========================
# 🌐 HTTP / Retry (opcional)
# ===========================
MAX_RETRIES: int = int(os.getenv("MAX_RETRIES", "5"))
BACKOFF_FACTOR: float = float(os.getenv("BACKOFF_FACTOR", "1.5"))

def get_retry_config() -> Tuple[int, float]:
    """Atalho para libs de HTTP (requests/urllib3/httpx)"""
    return MAX_RETRIES, BACKOFF_FACTOR

# ===========================
# 🧰 Helpers de log seguro
# ===========================
def _mask_token(token: Optional[str], head: int = 4, tail: int = 3) -> str:
    """Mascara tokens longos: mostra só o começo/fim e o tamanho total."""
    if not token:
        return "MISSING"
    if len(token) <= head + tail:
        return "*" * len(token)
    return f"{token[:head]}...{token[-tail:]} (len={len(token)})"

def _preview(text: Optional[str], n: int = 30) -> str:
    """Mostra apenas um prefixo de strings não sensíveis (ex.: URLs)."""
    if not text:
        return "MISSING"
    s = str(text)
    return s[:n] + ("..." if len(s) > n else "")

def _mask_board_id(board_id: Optional[int]) -> str:
    """
    Exibe apenas os 3 primeiros dígitos do ID do board, no formato '123...'.
    Retorna 'MISSING' se não configurado.
    """
    if board_id is None:
        return "MISSING"
    s = str(board_id)
    return (s[:3] + "...") if len(s) > 3 else s

# ===========================
# 🔍 Validação opcional
# ===========================
def check_required_envs() -> None:
    """
    Valida a presença das variáveis mínimas e a integridade do JSON.
    Não imprime valores sensíveis, apenas quais chaves estão faltando.
    """
    missing = [
        var for var, val in [
            ("ALTERDATA_USER", ALTERDATA_USER),
            ("ALTERDATA_PASS", ALTERDATA_PASS),
            ("ALTERDATA_BASE_URL", ALTERDATA_BASE_URL),
            ("MONDAY_API_TOKEN", MONDAY_API_TOKEN),
            ("MONDAY_BASE_URL", MONDAY_BASE_URL),
            ("BOARD_CONTAS_A_PAGAR", BOARD_CONTAS_A_PAGAR),
            ("GROUPS_CONTAS_JSON", GROUPS_CONTAS_JSON if GROUPS_CONTAS_JSON else None),
            ("MONDAY_COLS_JSON", MONDAY_COLS_JSON if MONDAY_COLS_JSON else None),
        ]
        if not val
    ]

    if missing:
        print(f"⚠️ Atenção: variáveis ausentes/inválidas no .env → {', '.join(missing)}")
        return

    # Resumo sem expor secrets; boards aparecem apenas com 3 dígitos
    print("✅ Variáveis essenciais carregadas.")
    print(f"• Bimer timeout (s): {BIMER_TIMEOUT_S}")
    print(f"• Monday URL: {_preview(MONDAY_BASE_URL, 40)}")
    print(f"• Monday Token: {_mask_token(MONDAY_API_TOKEN)}")
    print(f"• Board Contas a Pagar: {_mask_board_id(BOARD_CONTAS_A_PAGAR)}")
    print(f"• Grupos Contas: {len(GROUPS_CONTAS_JSON)} ids")
    if BOARD_REPROGRAMADOS is not None:
        print(f"• Board Reprogramados: {_mask_board_id(BOARD_REPROGRAMADOS)} | Grupos: {len(GROUPS_REPROGRAMADOS_JSON)} ids")
    print(f"• Colunas Monday (mapeadas): {len(MONDAY_COLS_JSON)}")
    print(f"• Retry: max_retries={MAX_RETRIES}, backoff_factor={BACKOFF_FACTOR}")

# ===========================
# 🧪 Execução direta (teste)
# ===========================
if __name__ == "__main__":
    try:
        check_required_envs()
    except ValueError as e:
        print(f"❌ Erro de configuração: {e}")
