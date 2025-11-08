from __future__ import annotations

import json
from typing import Dict, List, Optional, Tuple

import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from src.config.settings import (
    MONDAY_BASE_URL,
    MONDAY_API_TOKEN,
    BOARD_CONTAS_A_PAGAR,
    BOARD_REPROGRAMADOS,
    GROUPS_CONTAS_JSON,
    GROUPS_REPROGRAMADOS_JSON,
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

_MUT_CREATE_ITEM = """
mutation ($board_id: ID!, $group_id: String!, $item_name: String!, $column_values: JSON!) {
  create_item (board_id: $board_id, group_id: $group_id, item_name: $item_name, column_values: $column_values) {
    id
  }
}
"""

def _move_to_group(session: requests.Session, item_id: str, group_id: str) -> None:
    _gql(session, _MUT_MOVE_TO_GROUP, {"item_id": str(item_id), "group_id": str(group_id)})

def _delete_item(session: requests.Session, item_id: str) -> None:
    _gql(session, _MUT_DELETE_ITEM, {"item_id": str(item_id)})

def _create_item(
    session: requests.Session,
    board_id: str | int,
    group_id: str,
    item_name: str,
    column_values: dict
) -> str:
    vars_ = {
        "board_id": str(board_id),
        "group_id": group_id,
        "item_name": item_name,
        "column_values": json.dumps(column_values, ensure_ascii=False),
    }
    data = _gql(session, _MUT_CREATE_ITEM, vars_)
    return str(data["create_item"]["id"])

# ===========================
# 🧰 Helpers
# ===========================
_COLS = {
    "name": "name",
    "id_bimer": "text_mkw4q0st",
    "dt_venc": "date_mkqxvzeq",
    "dt_reprogramado": "date_mksyqn1m",
}

def _norm(v) -> str:
    return "" if v is None else str(v).strip()

def _date_val(v) -> Optional[dict]:
    s = _norm(v)
    if not s:
        return None
    return {"date": s[:10]}

def _pick_group_defaults() -> Tuple[Optional[str], Optional[str]]:
    group_contas = GROUPS_CONTAS_JSON[0] if GROUPS_CONTAS_JSON else None
    group_reprog = GROUPS_REPROGRAMADOS_JSON[0] if GROUPS_REPROGRAMADOS_JSON else None
    return group_contas, group_reprog

def _make_minimal_cv(bimer_id: str, df_hint: Optional[pd.DataFrame] = None) -> Tuple[str, dict]:
    item_name = str(bimer_id)
    column_values = {_COLS["id_bimer"]: str(bimer_id)}

    if df_hint is not None and not df_hint.empty and "ID" in df_hint.columns:
        row = df_hint.loc[df_hint["ID"].astype(str).str.strip() == str(bimer_id).strip()]
        if not row.empty:
            r = row.iloc[0]
            item_name = _norm(r.get("Numero af")) or _norm(r.get("Nr. título")) or item_name
            v = _date_val(r.get("Dt. venc. Original"))
            if v:
                column_values[_COLS["dt_venc"]] = v
            v = _date_val(r.get("Dt. Reprogramado"))
            if v:
                column_values[_COLS["dt_reprogramado"]] = v

    return item_name, column_values

# ===========================
# 🧹 Núcleo da Deduplicação (com logs internos)
# ===========================
def deduplicate_cross_boards(
    df_all_monday: pd.DataFrame,
    df_details_optional: Optional[pd.DataFrame] = None,
    apply_changes: bool = False,
    verbose: bool = True,
) -> Dict[str, object]:

    if verbose:
        print("\n1️⃣2️⃣ Executando deduplicação{}...".format(" (dry-run)" if not apply_changes else ""))

    if df_all_monday is None or df_all_monday.empty:
        summary = {
            "duplicate_ids_count": 0,
            "moved": 0,
            "created": 0,
            "deleted": 0,
            "warnings": ["DataFrame do Monday vazio — nada a deduplicar."],
            "dry_run": not apply_changes,
        }
        if verbose:
            print("🔎 IDs duplicados únicos (cross-board): 0")
            print("✅ Movidos: 0 | ✅ Criados: 0 | ✅ Deletados: 0")
            print("⚠️ Avisos:")
            print(" - DataFrame do Monday vazio — nada a deduplicar.")
        return summary

    board_contas = str(BOARD_CONTAS_A_PAGAR) if BOARD_CONTAS_A_PAGAR else None
    board_reprog = str(BOARD_REPROGRAMADOS) if BOARD_REPROGRAMADOS else None
    group_contas, group_reprog = _pick_group_defaults()

    if not board_contas or not group_contas:
        summary = {
            "duplicate_ids_count": 0,
            "moved": 0,
            "created": 0,
            "deleted": 0,
            "warnings": ["Config ausente: BOARD_CONTAS_A_PAGAR e/ou GROUPS_CONTAS_JSON."],
            "dry_run": not apply_changes,
        }
        if verbose:
            print("🔎 IDs duplicados únicos (cross-board): 0")
            print("✅ Movidos: 0 | ✅ Criados: 0 | ✅ Deletados: 0")
            print("⚠️ Avisos:")
            print(" - Config ausente: BOARD_CONTAS_A_PAGAR e/ou GROUPS_CONTAS_JSON.")
        return summary

    session = _build_monday_session() if apply_changes else None

    # Normalização leve
    df = df_all_monday.copy()
    for col in ["Board ID", "ID (Monday)", "ID do Grupo", "Numero af", "ID (Bimer)", "Board", "Nome do Grupo"]:
        if col in df.columns:
            df[col] = df[col].astype(str).str.strip()

    # IDs (Bimer) duplicados
    key_col = "ID (Bimer)"
    counts = (
        df[key_col]
        .where(df[key_col].astype(str).str.strip() != "", None)
        .dropna()
        .astype(str).str.strip()
        .value_counts()
    )
    duplicate_ids = counts[counts > 1].index.tolist()
    duplicate_ids_count = len(duplicate_ids)

    moved = created = deleted = 0
    warnings: List[str] = []

    if verbose:
        print(f"🔎 IDs duplicados únicos (cross-board): {duplicate_ids_count}")

    for bimer_id in duplicate_ids:
        occurrences = df.loc[df[key_col].astype(str).str.strip() == str(bimer_id).strip()].copy()
        if occurrences.empty:
            continue

        boards_present = set(occurrences["Board ID"].unique())
        survivor_id: Optional[str] = None

        # Garantir o sobrevivente em Contas
        if board_contas in boards_present:
            occ_contas = occurrences[occurrences["Board ID"] == board_contas]
            if not occ_contas.empty:
                in_target = occ_contas.loc[occ_contas["ID do Grupo"] == group_contas]
                if not in_target.empty:
                    survivor_id = in_target.iloc[0]["ID (Monday)"]
                else:
                    survivor_id = occ_contas.iloc[0]["ID (Monday)"]
                    if apply_changes and session is not None:
                        try:
                            _move_to_group(session, survivor_id, group_contas)
                            moved += 1
                        except Exception as e:
                            warnings.append(f"[{bimer_id}] mover {survivor_id} → {group_contas}: {e}")
        else:
            # Criar mínimo em Contas
            item_name, column_values = _make_minimal_cv(bimer_id, df_details_optional)
            if apply_changes and session is not None:
                try:
                    survivor_id = _create_item(session, board_contas, group_contas, item_name, column_values)
                    created += 1
                except Exception as e:
                    warnings.append(f"[{bimer_id}] criar no board Contas falhou: {e}")
                    survivor_id = None

        if not survivor_id:
            # Sem sobrevivente, não arriscar exclusões
            continue

        # Deletar as demais ocorrências
        to_delete = occurrences.loc[occurrences["ID (Monday)"] != survivor_id]
        if apply_changes and session is not None and not to_delete.empty:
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
        "dry_run": (not apply_changes),
    }

    if verbose:
        print(f"✅ Movidos: {summary['moved']} | ✅ Criados: {summary['created']} | ✅ Deletados: {summary['deleted']}")
        if summary["warnings"]:
            print("⚠️ Avisos:")
            for w in summary["warnings"]:
                print(" -", w)

    return summary
