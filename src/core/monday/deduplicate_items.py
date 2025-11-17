from __future__ import annotations

import json
from typing import Dict, List, Optional

import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from src.config.settings import (
    MONDAY_BASE_URL,
    MONDAY_API_TOKEN,
    BOARD_CONTAS_A_PAGAR,
    GROUPS_CONTAS_JSON,
    get_retry_config,
)

# ===========================
# 🔌 Sessão / GraphQL
# ===========================
def _build_monday_session() -> requests.Session:
    max_retries, backoff = get_retry_config()
    retry_strategy = Retry(
        total=max_retries,
        connect=max_retries,
        read=max_retries,
        status=max_retries,
        backoff_factor=backoff,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods={"POST"},
        respect_retry_after_header=True,
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry_strategy, pool_connections=20, pool_maxsize=20)
    s = requests.Session()
    s.mount("https://", adapter)
    s.headers.update({"Authorization": MONDAY_API_TOKEN or "", "Content-Type": "application/json"})
    return s


def _gql(session: requests.Session, query: str, variables: dict, timeout: int = 30) -> dict:
    payload = {"query": query, "variables": variables}
    resp = session.post(MONDAY_BASE_URL, data=json.dumps(payload), timeout=timeout)
    if resp.status_code != 200:
        snippet = (resp.text or "")[:300]
        raise RuntimeError(f"HTTP {resp.status_code}: {snippet}")
    data = resp.json()
    if "errors" in data:
        raise RuntimeError(f"GraphQL errors: {data['errors']}")
    return data["data"]


# ===========================
# 🧬 Mutations
# ===========================
_MUT_MOVE_TO_GROUP = """
mutation ($item_id: ID!, $group_id: String!) {
  move_item_to_group (item_id: $item_id, group_id: $group_id) { id }
}
"""

_MUT_DELETE_ITEM = """
mutation ($item_id: ID!) {
  delete_item (item_id: $item_id) { id }
}
"""


def _move_to_group(session: requests.Session, item_id: str, group_id: str) -> None:
    _gql(session, _MUT_MOVE_TO_GROUP, {"item_id": str(item_id), "group_id": str(group_id)})


def _delete_item(session: requests.Session, item_id: str) -> None:
    _gql(session, _MUT_DELETE_ITEM, {"item_id": str(item_id)})


# ===========================
# 🧹 Deduplicação Global (apenas dentro do board Contas a Pagar)
# ===========================
def deduplicate_cross_boards(
    df_all_monday: pd.DataFrame,
    apply_changes: bool = False,
    verbose: bool = True,
) -> Dict[str, object]:

    if verbose:
        print("\n1️⃣2️⃣ Executando deduplicação no board Contas a Pagar{}...".format(
            " (dry-run)" if not apply_changes else ""
        ))

    if df_all_monday is None or df_all_monday.empty:
        msg = "DataFrame do Monday vazio — nada a deduplicar."
        if verbose:
            print(f"⚠️ {msg}")
        return {
            "duplicate_ids_count": 0,
            "moved": 0,
            "created": 0,
            "deleted": 0,
            "warnings": [msg],
            "dry_run": not apply_changes,
            "created_ids_bimer": [],
        }

    board_contas = str(BOARD_CONTAS_A_PAGAR) if BOARD_CONTAS_A_PAGAR else None
    group_contas = GROUPS_CONTAS_JSON[0] if GROUPS_CONTAS_JSON else None
    if not board_contas or not group_contas:
        msg = "Config ausente: BOARD_CONTAS_A_PAGAR e/ou GROUPS_CONTAS_JSON."
        if verbose:
            print(f"⚠️ {msg}")
        return {
            "duplicate_ids_count": 0,
            "moved": 0,
            "created": 0,
            "deleted": 0,
            "warnings": [msg],
            "dry_run": not apply_changes,
            "created_ids_bimer": [],
        }

    session = _build_monday_session() if apply_changes else None
    df = df_all_monday.copy()

    # Normalização de colunas-chave
    for col in ["Board ID", "ID (Monday)", "ID (Bimer)", "ID do Grupo", "Board"]:
        if col in df.columns:
            df[col] = df[col].astype(str).str.strip()

    key_col = "ID (Bimer)"
    df = df[df[key_col].notna() & df[key_col].astype(str).str.strip().ne("")]

    counts = df[key_col].astype(str).str.strip().value_counts()
    duplicate_ids = counts[counts > 1].index.tolist()
    duplicate_ids_count = len(duplicate_ids)

    moved = 0
    deleted = 0
    created = 0  # não usamos mais criação, mas mantemos no resumo
    warnings: List[str] = []
    created_ids_bimer: List[str] = []

    if verbose:
        print(f"🔎 IDs duplicados únicos (global): {duplicate_ids_count}")

    # Processa cada ID (Bimer) duplicado
    for bimer_id in duplicate_ids:
        bimer_id_str = str(bimer_id).strip()
        occurrences = df[df[key_col].astype(str).str.strip() == bimer_id_str]
        if occurrences.empty:
            continue

        # Preferência: um item no próprio board Contas a Pagar
        in_contas = occurrences[occurrences["Board ID"] == board_contas]

        if not in_contas.empty:
            survivor_id = in_contas.iloc[0]["ID (Monday)"]
            survivor_group = in_contas.iloc[0].get("ID do Grupo")
        else:
            # Em teoria, com o cenário atual só existe o board de Contas a Pagar.
            # Caso apareçam linhas de outro board, escolhemos a primeira como sobrevivente,
            # mas não recriamos nada nem movemos de board.
            survivor_id = occurrences.iloc[0]["ID (Monday)"]
            survivor_group = occurrences.iloc[0].get("ID do Grupo")
            warnings.append(
                f"[{bimer_id_str}] Não há ocorrência no board Contas a Pagar. "
                f"Sobrevivente escolhido: item {survivor_id} (board_id={occurrences.iloc[0].get('Board ID')})."
            )

        # Mover sobrevivente para o grupo padrão, se necessário
        if apply_changes and session is not None:
            if survivor_group != group_contas:
                try:
                    _move_to_group(session, survivor_id, group_contas)
                    moved += 1
                except Exception as e:
                    warnings.append(f"[{bimer_id_str}] mover {survivor_id} → {group_contas}: {e}")

        # Deletar duplicatas restantes
        if apply_changes and session is not None:
            to_delete = occurrences.loc[occurrences["ID (Monday)"] != survivor_id]
            for _, row in to_delete.iterrows():
                item_id_del = row["ID (Monday)"]
                try:
                    _delete_item(session, item_id_del)
                    deleted += 1
                except Exception as e:
                    warnings.append(f"[{bimer_id_str}] deletar {item_id_del}: {e}")

    summary = {
        "duplicate_ids_count": int(duplicate_ids_count),
        "moved": int(moved),
        "created": int(created),              # sempre 0 neste cenário
        "deleted": int(deleted),
        "warnings": warnings,
        "dry_run": not apply_changes,
        "created_ids_bimer": created_ids_bimer,  # sempre lista vazia
    }

    if verbose:
        print(f"✅ Movidos: {moved} | ❌ Deletados: {deleted}")
        if warnings:
            print("⚠️ Avisos:")
            for w in warnings:
                print(" -", w)

    return summary
