from __future__ import annotations

from typing import Any, Dict, List, Optional

import json
import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from src.config.settings import (
    MONDAY_BASE_URL,
    MONDAY_API_TOKEN,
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
# 🧬 Mutation de delete
# ===========================
_MUT_DELETE_ITEM = """
mutation ($item_id: ID!) {
  delete_item (item_id: $item_id) { id }
}
"""


def _delete_item(session: requests.Session, item_id: str) -> None:
    _gql(session, _MUT_DELETE_ITEM, {"item_id": str(item_id)})


# ===========================
# 🧼 Normalização de datas (igual ao main)
# ===========================
def _normalize_date_columns_iso(df: pd.DataFrame, columns: list[str]) -> None:
    for col in columns:
        if col in df.columns:
            df.loc[:, col] = (
                df[col]
                .astype(str)
                .str.replace("NaT", "", regex=False)
                .str.replace("None", "", regex=False)
                .str.slice(0, 10)
            )


# ===========================
# 🔄 Sincronizar datas (deletar + recriar)
# ===========================
def sync_due_dates_from_diff(
    df_diff_dates: pd.DataFrame,
    cost_centers_map: dict,
    apply_changes: bool = False,
    verbose: bool = True,
) -> Dict[str, Any]:

    if df_diff_dates is None or df_diff_dates.empty:
        msg = "DataFrame de diferenças de datas está vazio — nada para sincronizar."
        if verbose:
            print(f"ℹ️ {msg}")
        return {
            "diff_rows": 0,
            "bimer_ids_count": 0,
            "monday_ids_deleted": 0,
            "delete_failures": [],
            "created_count": 0,
            "created_ids": [],
            "dry_run": not apply_changes,
        }

    # Validação mínima de colunas
    for col_needed in ["ID (Bimer)", "ID (Monday)"]:
        if col_needed not in df_diff_dates.columns:
            raise ValueError(f"df_diff_dates deve conter a coluna '{col_needed}'")

    # IDs únicos do Bimer (para enriquecer) e do Monday (para deletar)
    ids_bimer = (
        df_diff_dates["ID (Bimer)"]
        .dropna()
        .astype(str)
        .str.strip()
        .loc[lambda s: s.ne("")]
        .unique()
        .tolist()
    )

    ids_monday = (
        df_diff_dates["ID (Monday)"]
        .dropna()
        .astype(str)
        .str.strip()
        .loc[lambda s: s.ne("")]
        .unique()
        .tolist()
    )

    if verbose:
        print(f"   🔢 Linhas com diferenças de datas: {len(df_diff_dates)}")
        print(f"   🔹 IDs (Bimer) distintos a atualizar: {len(ids_bimer)}")
        print(f"   🔹 IDs (Monday) distintos a excluir: {len(ids_monday)}")

    # Modo simulação
    if not apply_changes:
        if verbose:
            print("🧪 Modo simulação (apply_changes=False): nada será deletado/criado, apenas relatório.")
        return {
            "diff_rows": int(len(df_diff_dates)),
            "bimer_ids_count": len(ids_bimer),
            "monday_ids_deleted": 0,
            "delete_failures": [],
            "created_count": 0,
            "created_ids": [],
            "dry_run": True,
        }

    # ===========================
    # 1) Deletar itens antigos no Monday
    # ===========================
    session = _build_monday_session()
    deleted_ok = 0
    delete_failures: List[str] = []

    if verbose:
        print("\n🗑️ Deletando itens desatualizados no Monday...")

    for item_id in ids_monday:
        try:
            _delete_item(session, item_id)
            deleted_ok += 1
        except Exception as e:
            delete_failures.append(f"{item_id}: {e}")

    if verbose:
        print(f"   ✅ Itens deletados: {deleted_ok}")
        if delete_failures:
            print(f"   ⚠️ Falhas ao deletar: {len(delete_failures)} (mostrando até 30)")
            for msg in delete_failures[:30]:
                print("    -", msg)

    # ===========================
    # 2) Enriquecer IDs do Bimer
    # ===========================
    if verbose:
        print("\n📦 Enriquecendo pagamentos no Bimer para recriação...")

    df_enriq = enrich_payables_details(
        new_bimer_ids=ids_bimer,
        cost_centers_map=cost_centers_map or {},
        max_workers=8,
    )

    if df_enriq is None or df_enriq.empty:
        if verbose:
            print("⚠️ Enriquecimento retornou DataFrame vazio — nada será recriado.")
        return {
            "diff_rows": int(len(df_diff_dates)),
            "bimer_ids_count": len(ids_bimer),
            "monday_ids_deleted": int(deleted_ok),
            "delete_failures": delete_failures,
            "created_count": 0,
            "created_ids": [],
            "dry_run": False,
        }

    # Normalizar datas principais (mesma lógica do main)
    _normalize_date_columns_iso(
        df_enriq,
        ["Dt. venc. Original", "Dt. da Realização", "Dt. Reprogramado"],
    )

    if verbose:
        print(f"   ✅ Pagamentos enriquecidos: {len(df_enriq)}")

    # ===========================
    # 3) Recriar itens no Monday
    # ===========================
    if verbose:
        print("\n📥 Recriando itens no board Contas a Pagar...")

    created_ids = create_monday_items(df_enriq)
    created_count = len(created_ids)

    if verbose:
        print(f"   ✅ Itens recriados no Monday: {created_count}")

    return {
        "diff_rows": int(len(df_diff_dates)),
        "bimer_ids_count": len(ids_bimer),
        "monday_ids_deleted": int(deleted_ok),
        "delete_failures": delete_failures,
        "created_count": int(created_count),
        "created_ids": created_ids,
        "dry_run": False,
    }
