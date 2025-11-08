from __future__ import annotations

import re
from typing import Dict, Iterable, Optional, Set, Tuple

import pandas as pd


def _clean_invisibles(text: str) -> str:
    if text is None:
        return ""
    return text.replace("\u200b", "").replace("\u00A0", " ")


def _norm_id(value) -> str:
    text = "" if value is None else str(value)
    text = _clean_invisibles(text).strip()
    text = re.sub(r"\s+", " ", text)
    return text.upper()


def find_monday_orphans(
    df_monday_all: pd.DataFrame,
    df_sem_exclusao: pd.DataFrame,
    target_board_ids: Optional[Iterable[str]] = None,
    include_empty_id: bool = True,
) -> Tuple[pd.DataFrame, pd.DataFrame, Dict[str, int]]:
  
    if df_monday_all is None or df_monday_all.empty:
        print("ℹ️ Monday: DataFrame vazio — nada para procurar órfãos.")
        return pd.DataFrame(), pd.DataFrame(), {
            "valid_ids_count": 0,
            "items_in_target": 0,
            "orphans_count": 0,
        }

    if df_sem_exclusao is None or df_sem_exclusao.empty or "ID" not in df_sem_exclusao.columns:
        raise RuntimeError("df_sem_exclusao inválido: precisa conter a coluna 'ID' com IDs válidos do Bimer.")

    # --- Normalização leve da base do Monday
    df_monday_norm = df_monday_all.copy()
    for col in ["Board", "Board ID", "ID (Monday)", "ID do Grupo", "Numero af", "ID (Bimer)", "Nome do Grupo"]:
        if col in df_monday_norm.columns:
            df_monday_norm[col] = (
                df_monday_norm[col]
                .astype(str)
                .fillna("")
                .map(_clean_invisibles)
                .str.strip()
            )

    df_monday_norm["Board ID"] = df_monday_norm["Board ID"].astype(str)
    df_monday_norm["ID (Bimer) [norm]"] = df_monday_norm["ID (Bimer)"].map(_norm_id)

    # --- Conjunto de IDs válidos no Bimer
    valid_ids_set: Set[str] = set(
        df_sem_exclusao["ID"].dropna().astype(str).map(_norm_id)
    )

    # --- Filtra boards alvo (se fornecidos)
    if target_board_ids:
        target_ids_set = {str(board_id) for board_id in target_board_ids}
        mask_target_boards = df_monday_norm["Board ID"].isin(target_ids_set)
    else:
        # Sem filtro → todos os boards
        mask_target_boards = pd.Series(True, index=df_monday_norm.index)

    # --- Seleção de órfãos
    if include_empty_id:
        # órfão = NÃO pertence ao conjunto de válidos (inclui vazios)
        mask_orphan = ~df_monday_norm["ID (Bimer) [norm]"].isin(valid_ids_set)
    else:
        # órfão = NÃO pertence ao conjunto E NÃO está vazio
        mask_orphan = (df_monday_norm["ID (Bimer) [norm]"] != "") & (
            ~df_monday_norm["ID (Bimer) [norm]"].isin(valid_ids_set)
        )

    df_orphans = df_monday_norm.loc[mask_target_boards & mask_orphan].copy()

    # --- Visão amigável
    friendly_cols = [
        "ID (Monday)",
        "ID (Bimer)",
        "Numero af",
        "Board",
        "Nome do Grupo",
        "ID do Grupo",
    ]
    friendly_cols = [c for c in friendly_cols if c in df_orphans.columns]
    df_orphans_view = (
        df_orphans[friendly_cols]
        .rename(columns={"ID (Monday)": "Id do Monday"})
        .reset_index(drop=True)
    )

    metrics: Dict[str, int] = {
        "valid_ids_count": len(valid_ids_set),
        "items_in_target": int(mask_target_boards.sum()),
        "orphans_count": len(df_orphans),
    }

    return df_orphans, df_orphans_view, metrics
