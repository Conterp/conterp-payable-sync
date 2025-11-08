# src/utils/compare_new_ids.py
from __future__ import annotations

from typing import Set, Tuple
import pandas as pd


def _normalize_id_series(series: pd.Series) -> pd.Series:
    """
    Normaliza uma série de IDs: remove nulos, converte para string e aplica strip().
    """
    return (
        series.dropna()
        .astype(str)
        .str.strip()
    )


def find_new_bimer_ids(
    df_bimer_filtered: pd.DataFrame,
    df_monday_existing: pd.DataFrame,
    bimer_id_col: str = "ID",
    monday_bimer_id_col: str = "ID (Bimer)",
) -> Tuple[Set[str], pd.DataFrame]:
  
    # validações mínimas
    missing_bimer_cols = [c for c in [bimer_id_col] if c not in df_bimer_filtered.columns]
    if missing_bimer_cols:
        raise ValueError(f"Coluna(s) ausente(s) no df_bimer_filtered: {', '.join(missing_bimer_cols)}")

    missing_monday_cols = [c for c in [monday_bimer_id_col] if c not in df_monday_existing.columns]
    if missing_monday_cols:
        raise ValueError(f"Coluna(s) ausente(s) no df_monday_existing: {', '.join(missing_monday_cols)}")

    # normalização
    bimer_ids_norm = _normalize_id_series(df_bimer_filtered[bimer_id_col])
    monday_ids_norm = _normalize_id_series(df_monday_existing[monday_bimer_id_col])

    # diferença de conjuntos
    new_ids: Set[str] = set(bimer_ids_norm) - set(monday_ids_norm)

    # dataframe final só com os novos
    df_new_rows = (
        df_bimer_filtered[df_bimer_filtered[bimer_id_col].astype(str).str.strip().isin(new_ids)]
        .copy()
        .reset_index(drop=True)
    )

    return new_ids, df_new_rows


# Uso rápido (opcional): python -m src.utils.compare_new_ids
if __name__ == "__main__":
    # exemplo mínimo com dados fictícios
    df_sem_exclusao = pd.DataFrame(
        {
            "ID": ["A", "B", "C", "D", None, "  E  "],
            "DataBaixa": ["0001-01-01", "0001-01-01", "0001-01-01", "0001-01-01", None, "0001-01-01"],
            "DataExclusao": [None, "", None, "0001-01-01", None, None],
        }
    )

    df_monday_existentes = pd.DataFrame(
        {
            "ID (Bimer)": ["B", "C", "X", "Y", "Z"]
        }
    )

    ids_novos, df_novos_ids = find_new_bimer_ids(df_sem_exclusao, df_monday_existentes)

    print(df_novos_ids)
    print(f"Total de IDs novos (no Bimer e NÃO no Monday): {len(df_novos_ids)}")
    print(f"Conjunto de IDs novos: {ids_novos}")
