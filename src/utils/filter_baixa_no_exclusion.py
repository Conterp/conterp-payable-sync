from __future__ import annotations

import pandas as pd


def filter_unpaid_without_exclusion(
    df_baixas: pd.DataFrame,
    baixa_col: str = "DataBaixa",
    exclusao_col: str = "DataExclusao",
) -> pd.DataFrame:
    
    # validação mínima
    missing = [c for c in (baixa_col, exclusao_col) if c not in df_baixas.columns]
    if missing:
        raise ValueError(f"Colunas ausentes no DataFrame: {', '.join(missing)}")

    mask_baixa_0001 = df_baixas[baixa_col].astype(str).str.startswith("0001", na=False)
    mask_sem_exclusao = (
        df_baixas[exclusao_col].isna()
        | (df_baixas[exclusao_col] == "")
        | df_baixas[exclusao_col].astype(str).str.startswith("0001", na=False)
    )

    df_result = (
        df_baixas.loc[mask_baixa_0001 & mask_sem_exclusao]
        .copy()
        .reset_index(drop=True)
    )
    return df_result


def count_unpaid_without_exclusion(
    df_baixas: pd.DataFrame,
    baixa_col: str = "DataBaixa",
    exclusao_col: str = "DataExclusao",
) -> int:
    """
    Retorna a quantidade de linhas que passariam no filtro `filter_unpaid_without_exclusion`.
    """
    return len(
        filter_unpaid_without_exclusion(df_baixas, baixa_col=baixa_col, exclusao_col=exclusao_col)
    )


# Uso rápido (opcional): python -m src.utils.payables_filters
if __name__ == "__main__":
    # Exemplo mínimo de uso com dados fictícios
    sample = pd.DataFrame(
        {
            "ID": ["A", "B", "C", "D", "E"],
            "DataBaixa": ["0001-01-01", "2024-01-04", "0001-01-01", "0001-01-01", "2024-05-10"],
            "DataExclusao": ["", None, "0001-01-01", "2025-01-23", None],
        }
    )

    filtered = filter_unpaid_without_exclusion(sample)
    print(filtered)
    print(f"Total (DataBaixa '0001...' e SEM DataExclusao): {len(filtered)}")
