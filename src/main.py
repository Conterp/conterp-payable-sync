from __future__ import annotations

import json
import sys
import pandas as pd

from src.config.settings import check_required_envs
from src.utils.bimer_params_dates import build_params
from src.core.bimer.fetch_counts_payments import fetch_counts_payments
from src.core.bimer.fetch_cost_centers import fetch_cost_centers
from src.core.bimer.fetch_payables import fetch_payables
from src.utils.filter_baixa_no_exclusion import filter_unpaid_without_exclusion
from src.core.monday.monday_read_all import read_targets_and_consolidate
from src.utils.compare_new_ids import find_new_bimer_ids
from src.core.bimer.enrich_payables import enrich_payables_details
from src.core.monday.create_new_items import create_monday_items
from src.utils.find_monday_duplicates import find_monday_duplicates
from src.core.monday.deduplicate_items import deduplicate_cross_boards
from src.core.monday.delete_orphans import delete_orphans
from src.core.monday.decrement_reprogrammed_days import run_reprogrammed_days_maintenance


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


def main() -> int:
    print("\n🚀 Iniciando automação CONTERP PAID SYNC\n")

    # 1) Sanity check das variáveis de ambiente
    print("1️⃣  Validando variáveis de ambiente...")
    check_required_envs()

    # 2) Parâmetros de data/consulta para o Bimer
    print("\n2️⃣  Montando parâmetros de consulta do Bimer...")
    bimer_params = build_params()
    print("   Parâmetros:", json.dumps(bimer_params, indent=2, ensure_ascii=False))

    # 3) Contagem rápida (páginas e total de pagamentos)
    print("\n3️⃣  Consultando contagem de páginas e pagamentos no Bimer...")
    total_paginas, total_registros = fetch_counts_payments(bimer_params)
    print(f"📃Total de Páginas: {total_paginas}")
    print(f"📃Total de Pagamentos: {total_registros}")

    # 4) Centros de Custo (mapa id->nome)
    print("\n4️⃣  Buscando Centros de Custo no Bimer...")
    cost_centers = fetch_cost_centers()
    if cost_centers:
        preview_cc = dict(list(cost_centers.items())[:5])
        print("   Exemplo (primeiros 5):", json.dumps(preview_cc, indent=2, ensure_ascii=False))
    else:
        print("   ⚠️ Nenhum Centro de Custo retornado.")

    # 5) Títulos (ID, DataBaixa, DataExclusao)
    print("\n5️⃣  Buscando títulos (Bimer) - ID / DataBaixa / DataExclusao...")
    _, _, df_baixas = fetch_payables(bimer_params, fetch_all=True)
    print(f"\n✅ Existem {len(df_baixas)} Pagamentos no Total.")
    if not df_baixas.empty:
        print(df_baixas)

    # 6) Filtro: “DataBaixa começa com 0001” e SEM DataExclusao
    print("\n6️⃣  Filtrando títulos Sem Baixa e Sem Exclusão")
    df_sem_exclusao = filter_unpaid_without_exclusion(df_baixas)
    print(f"   \n🧮 Filtrados: {len(df_sem_exclusao)}")
    if not df_sem_exclusao.empty:
        print(df_sem_exclusao)

    # 7) Monday: ler boards/grupos configurados e consolidar
    print("\n7️⃣  Lendo itens do Monday (boards e grupos configurados)...")
    df_monday_existentes, ids_bimer_existentes = read_targets_and_consolidate()
    print(f"\n   ✅ Monday consolidado: {len(df_monday_existentes)} itens de {df_monday_existentes['Board'].nunique()} board(s).")
    print(f"   🔎 IDs (Bimer) únicos no Monday: {len(ids_bimer_existentes)}")
    if not df_monday_existentes.empty:
        print(df_monday_existentes)

    # 8) Diferença: IDs do Bimer (filtrados) que NÃO estão no Monday
    print("\n8️⃣  Comparando: novos IDs do Bimer que não estão no Monday...")
    ids_novos, df_novos_ids = find_new_bimer_ids(
        df_bimer_filtered=df_sem_exclusao,
        df_monday_existing=df_monday_existentes,
        bimer_id_col="ID",
        monday_bimer_id_col="ID (Bimer)",
    )
    print(f"   ✨ Total de IDs novos: {len(ids_novos)}")
    if not df_novos_ids.empty:
        print(df_novos_ids)

    # 9) Enriquecimento dos novos IDs
    print("\n9️⃣  Enriquecendo novos IDs com detalhes do Bimer...")
    if ids_novos:
        df_enriquecido = enrich_payables_details(
            new_bimer_ids=ids_novos,
            cost_centers_map=cost_centers,
            max_workers=8,
        )
        print(f"   📦 Pagamentos enriquecidos: {len(df_enriquecido)}")
        if not df_enriquecido.empty:
            _normalize_date_columns_iso(
                df_enriquecido,
                ["Dt. venc. Original", "Dt. da Realização", "Dt. Reprogramado"],
            )
            print(df_enriquecido)
    else:
        df_enriquecido = pd.DataFrame()
        print("   ℹ️ Não há novos IDs para enriquecer.")

    # 10) Envio para o Monday
    if not df_enriquecido.empty:
        print("\n🔟 Enviando novos itens para o Monday...")
        created_ids = create_monday_items(df_enriquecido)
        print(f"   ✅ Itens criados no Monday: {len(created_ids)}")
    else:
        print("\n🔟 Enviando novos itens para o Monday...")
        print("   ℹ️ Nada a enviar (df_enriquecido está vazio).")

    # 11) Recarregar Monday e identificar duplicados (preview)
    print("\n1️⃣1️⃣ Recarregando itens do Monday e procurando duplicados...")
    df_monday_all, _ = read_targets_and_consolidate()
    print(f"\n✅ Total coletado agora: {len(df_monday_all)} itens.")
    _, df_duplicados_view = find_monday_duplicates(df_monday_all, key_col="ID (Bimer)")
    if not df_duplicados_view.empty:
        print("\n🔁 Duplicados (visão amigável):")
        print(df_duplicados_view)
    else:
        print("\n🔁 Duplicados: nenhum encontrado.")

    # 12) Deduplicação cross-boards (logs internos)
    deduplicate_cross_boards(
        df_all_monday=df_monday_all,
        df_details_optional=df_enriquecido if not df_enriquecido.empty else None,
        cost_centers_map=cost_centers,   # adiciona o mapa completo de centros
        apply_changes=True,   # False = dry-run; True = aplica
        # verbose=True,       # padrão já é True
    )

    # 13) Limpeza de órfãos (logs internos)
    print("\n1️⃣3️⃣ Excluindo Orfãos do Monday...")
    delete_orphans(
        df_monday_all=df_monday_all,
        df_sem_exclusao=df_sem_exclusao,
        include_empty_id=True,   # também exclui itens sem "ID (Bimer)"
        apply_changes=True,      # False = só visualizar; True = excluir
        target_board_ids=None    # None => usa boards configurados (Contas/Reprogramados)
        # verbose=True,          # padrão já é True
    )

    print("\n1️⃣4️⃣ Decrementando 'Dias Reprogramados'...")
    df_monday_for_upload, reprog_summary = run_reprogrammed_days_maintenance(
        apply_changes=True,           # False = simulação; True = aplica
        sleep_between_seconds=0.20,   # respeita limitação de rate
        allowed_group_ids=None,       # None => usa os grupos de settings
        verbose=True,                 # logs internos
        return_dataframe=True,        # 👈 para capturar o DF atualizado
    )

    # IDs que tinham Dias Reprogramados = 0 (foram excluídos e devem voltar para Contas a Pagar)
    if "df_zeros_view" in reprog_summary:
        df_reprog_zeros = reprog_summary["df_zeros_view"]
        ids_reprog_contas_pagar = (
            df_reprog_zeros["ID (Bimer)"]
            .dropna().astype(str).str.strip().unique().tolist()
           )
        print(f"🔄 Itens com Dias Reprogramados=0: {len(ids_reprog_contas_pagar)} ID(s)")
    else:
        ids_reprog_contas_pagar = []
        print("ℹ️ Nenhuma linha de 'reprogramados=0' encontrada no resumo.")


    # 15 Enriquecer IDs vindos dos reprogramados=0 e criar no Contas a Pagar (evitando duplicar)
    print("\n1️⃣5️⃣ Enriquecendo e recriando itens vindos dos reprogramados=0...")

    if ids_reprog_contas_pagar:
        df_enriq_reprog = enrich_payables_details(
            new_bimer_ids=ids_reprog_contas_pagar,
            cost_centers_map=cost_centers,
            max_workers=8,
        )

        print(f"   📦 Pagamentos enriquecidos: {len(df_enriq_reprog)}")

        if not df_enriq_reprog.empty:
            _normalize_date_columns_iso(
                df_enriq_reprog,
                ["Dt. venc. Original", "Dt. da Realização", "Dt. Reprogramado"],
            )
            created_ids_reprog = create_monday_items(df_enriq_reprog)
            print(f"   ✅ Criados novamente em Contas a Pagar: {len(created_ids_reprog)}")
        else:
            print("   ⚠️ Nenhum detalhe retornado do Bimer.")
    else:
        print("   ℹ️ Nenhum ID de reprogramado=0 para recriar.")



    print("\n🏁 Fluxo principal concluído.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
