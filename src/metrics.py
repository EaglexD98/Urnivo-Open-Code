"""Metrics from countable reported ballots, independently of review status."""

from dataclasses import dataclass

import pandas as pd


STATE_ORDER = ["RECIBIDA", "VALIDADA", "OBSERVADA", "DUPLICADA", "DESCARTADA", "PENDIENTE"]


@dataclass(frozen=True)
class Summary:
    expected: int
    received: int
    validated: int
    observed: int
    duplicated: int
    rejected: int
    pending: int
    received_pct: float
    validated_pct: float
    included: int = 0


def validated_only(submissions: pd.DataFrame) -> pd.DataFrame:
    """Review filter for validated submissions; electoral sums use counted_only."""
    return submissions.loc[
        (submissions["estado"] == "VALIDADA")
        & submissions["en_catalogo"]
        & submissions["jrv_activa"]
    ].copy()


def counted_only(submissions: pd.DataFrame) -> pd.DataFrame:
    """Count reported observations without accepting duplicates or unsafe data."""
    return submissions.loc[
        submissions["incluida_en_conteo"]
        & submissions["estado"].isin(["VALIDADA", "OBSERVADA"])
        & submissions["en_catalogo"] & submissions["jrv_activa"]
    ].copy()


def build_summary(
    juntas: pd.DataFrame, submissions: pd.DataFrame | None = None
) -> Summary:
    counts = juntas["estado"].value_counts()
    expected = len(juntas)
    received = expected - int(counts.get("PENDIENTE", 0))
    validated = int(counts.get("VALIDADA", 0))
    return Summary(
        expected=expected, received=received, validated=validated,
        included=int(juntas["incluida_en_conteo"].sum()),
        observed=int(counts.get("OBSERVADA", 0)),
        duplicated=int(juntas["conflicto_duplicado"].sum()),
        rejected=(
            int((submissions["estado"] == "RECHAZADA").sum())
            if submissions is not None else 0
        ),
        pending=int(counts.get("PENDIENTE", 0)),
        received_pct=received / expected * 100 if expected else 0.0,
        validated_pct=validated / expected * 100 if expected else 0.0,
    )


def candidate_results(submissions: pd.DataFrame, candidates: pd.DataFrame) -> pd.DataFrame:
    accepted = counted_only(submissions)
    rows = []
    total_valid_votes = int(accepted["votos_validos"].sum())
    for candidate in candidates.loc[candidates["activo"]].sort_values("orden").itertuples():
        votes = int(
            accepted["candidate_votes"].map(
                lambda values: values.get(candidate.candidate_id, 0)
            ).sum()
        )
        rows.append({
            "candidate_id": candidate.candidate_id, "nombre": candidate.nombre,
            "lista": candidate.lista, "orden": candidate.orden, "votos": votes,
            "porcentaje": votes / total_valid_votes * 100 if total_valid_votes else 0.0,
        })
    return pd.DataFrame(rows)


def election_totals(submissions: pd.DataFrame) -> dict[str, int]:
    accepted = counted_only(submissions)
    totals = {
        "votos_validos": int(accepted["votos_validos"].sum()),
        "votos_blancos": int(accepted["votos_blancos"].sum()),
        "votos_nulos": int(accepted["votos_nulos"].sum()),
        "total_contabilizado": int(accepted["total_contabilizado"].sum()),
        "total_sufragantes_reportados": int(accepted["total_sufragantes"].sum()),
    }
    totals["diferencia_global"] = totals["total_contabilizado"] - totals["total_sufragantes_reportados"]
    return totals


def progress_by_recinto(juntas: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for recinto, group in juntas.groupby("recinto", sort=True):
        expected = len(group)
        received = int((group["estado"] != "PENDIENTE").sum())
        validated = group.loc[group["estado"] == "VALIDADA"]
        counted = group.loc[group["incluida_en_conteo"]]
        rows.append({
            "recinto": recinto, "jrv_esperadas": expected,
            "jrv_recibidas": received, "jrv_validadas": len(validated),
            "jrv_incluidas": len(counted),
            "jrv_observadas": int((group["estado"] == "OBSERVADA").sum()),
            "jrv_duplicadas": int(group["conflicto_duplicado"].sum()),
            "jrv_pendientes": int((group["estado"] == "PENDIENTE").sum()),
            "porcentaje_procesado": received / expected * 100 if expected else 0.0,
            "sufragantes_reportados": int(counted["total_sufragantes"].sum()),
        })
    return pd.DataFrame(rows)
