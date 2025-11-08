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
from src.core.bimer.enrich_payables import enrich_payables_details
from src.core.monday.create_new_items import create_monday_items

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
# 🧹 Deduplicação Global (com enriquecimento total)
# ===========================
def deduplicate_cross_boards(
    df_all_monday: pd.DataFrame,
    df_details_optional: Optional[pd.DataFrame] = None,
    cost_centers_map: Optional[dict] = None,
    apply_changes: bool = False,
    verbose: bool = True,
) -> Dict[str, object]:
    """
    Remove duplicatas intra/inter-board e garante 1 cópia por ID (Bimer),
    recriando itens completos no board Contas a Pagar se necessário.
    """

    if verbose:
        print("\n1️⃣2️⃣ Executando deduplicação global{}...".format(" (dry-run)" if not apply_changes else ""))

    if df_all_monday is None or df_all_monday.empty:
        msg = "DataFrame do Monday vazio — nada a deduplicar."
        if verbose:
            print(f"⚠️ {msg}")
        return {"duplicate_ids_count": 0, "moved": 0, "created": 0, "deleted": 0, "warnings": [msg], "dry_run": not apply_changes}

    board_contas = str(BOARD_CONTAS_A_PAGAR) if BOARD_CONTAS_A_PAGAR else None
    group_contas = GROUPS_CONTAS_JSON[0] if GROUPS_CONTAS_JSON else None
    if not board_contas or not group_contas:
        msg = "Config ausente: BOARD_CONTAS_A_PAGAR e/ou GROUPS_CONTAS_JSON."
        if verbose:
            print(f"⚠️ {msg}")
        return {"duplicate_ids_count": 0, "moved": 0, "created": 0, "deleted": 0, "warnings": [msg], "dry_run": not apply_changes}

    session = _build_monday_session() if apply_changes else None
    df = df_all_monday.copy()

    # Normalização
    for col in ["Board ID", "ID (Monday)", "ID (Bimer)", "ID do Grupo", "Board"]:
        if col in df.columns:
            df[col] = df[col].astype(str).str.strip()

    key_col = "ID (Bimer)"
    df = df[df[key_col].notna() & df[key_col].astype(str).str.strip().ne("")]

    counts = df[key_col].astype(str).value_counts()
    duplicate_ids = counts[counts > 1].index.tolist()
    duplicate_ids_count = len(duplicate_ids)

    moved = created = deleted = 0
    warnings: List[str] = []

    if verbose:
        print(f"🔎 IDs duplicados únicos (global): {duplicate_ids_count}")

    all_new_items = []

    for bimer_id in duplicate_ids:
        occurrences = df[df[key_col].astype(str).str.strip() == str(bimer_id).strip()]
        if occurrences.empty:
            continue

        survivor_id = None
        in_contas = occurrences[occurrences["Board ID"] == board_contas]

        # Já existe em Contas? Mantém/move.
        if not in_contas.empty:
            survivor_id = in_contas.iloc[0]["ID (Monday)"]
            if apply_changes and session is not None:
                group_now = in_contas.iloc[0].get("ID do Grupo")
                if group_now != group_contas:
                    try:
                        _move_to_group(session, survivor_id, group_contas)
                        moved += 1
                    except Exception as e:
                        warnings.append(f"[{bimer_id}] mover {survivor_id} → {group_contas}: {e}")
        else:
            # Não existe no Contas → recriar com enriquecimento completo
            if apply_changes:
                try:
                    df_enrich = enrich_payables_details(
                        new_bimer_ids=[bimer_id],
                        cost_centers_map=cost_centers_map or {},
                        max_workers=4,
                    )
                    if not df_enrich.empty:
                        _ = create_monday_items(df_enrich)
                        created += 1
                        all_new_items.append(bimer_id)
                    else:
                        warnings.append(f"[{bimer_id}] enriquecimento retornou vazio.")
                except Exception as e:
                    warnings.append(f"[{bimer_id}] falha ao enriquecer/criar: {e}")

        # Deletar duplicatas restantes
        if apply_changes and session is not None:
            to_delete = occurrences.loc[occurrences["ID (Monday)"] != survivor_id]
            for _, row in to_delete.iterrows():
                try:
                    _delete_item(session, row["ID (Monday)"])
                    deleted += 1
                except Exception as e:
                    warnings.append(f"[{bimer_id}] deletar {row['ID (Monday)']}: {e}")

    summary = {
        "duplicate_ids_count": int(duplicate_ids_count),
        "moved": int(moved),
        "created": int(created),
        "deleted": int(deleted),
        "warnings": warnings,
        "dry_run": not apply_changes,
        "created_ids_bimer": all_new_items,
    }

    if verbose:
        print(f"✅ Movidos: {moved} | ✅ Criados: {created} | ✅ Deletados: {deleted}")
        if all_new_items:
            print(f"   📦 IDs recriados no Contas a Pagar: {all_new_items}")
        if warnings:
            print("⚠️ Avisos:")
            for w in warnings:
                print(" -", w)

    return summary
