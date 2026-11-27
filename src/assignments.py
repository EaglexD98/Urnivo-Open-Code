"""Resolve configurable collector scopes without implementing authentication."""

from dataclasses import dataclass

import pandas as pd


@dataclass(frozen=True)
class AssignmentContext:
    collectors_by_username: dict[str, dict]
    allowed_jrv_by_collector: dict[str, frozenset[str]]

    def collector_for_username(self, username: str) -> dict | None:
        return self.collectors_by_username.get(username.strip())

    def is_authorized(self, collector_id: str, codigo_jrv: str) -> bool:
        return codigo_jrv in self.allowed_jrv_by_collector.get(collector_id, frozenset())


def assignment_scopes(
    master: pd.DataFrame, assignments: pd.DataFrame
) -> dict[str, frozenset[str]]:
    """Expand RECINTO/JRV assignments into sets of active JRV codes."""
    active = master.loc[master["activa"]]
    scopes: dict[str, set[str]] = {}
    for assignment in assignments.itertuples(index=False):
        allowed = scopes.setdefault(assignment.collector_id, set())
        if assignment.tipo == "RECINTO":
            allowed.update(
                active.loc[
                    active["codigo_recinto"] == assignment.objeto_id, "codigo_jrv"
                ]
            )
        elif assignment.tipo == "JRV":
            allowed.update(
                active.loc[active["codigo_jrv"] == assignment.objeto_id, "codigo_jrv"]
            )
    return {collector_id: frozenset(codes) for collector_id, codes in scopes.items()}


def build_assignment_context(
    master: pd.DataFrame, collectors: pd.DataFrame, assignments: pd.DataFrame
) -> AssignmentContext:
    collectors_by_username = {
        str(row["usuario"]): row.to_dict() for _, row in collectors.iterrows()
    }
    return AssignmentContext(
        collectors_by_username=collectors_by_username,
        allowed_jrv_by_collector=assignment_scopes(master, assignments),
    )


def authorized_usernames_for_jrv(
    codigo_jrv: str, collectors: pd.DataFrame, context: AssignmentContext
) -> list[str]:
    """Return active configured users allowed to submit one JRV."""
    active = collectors.loc[collectors["activo"]].sort_values("collector_id")
    return [
        row.usuario
        for row in active.itertuples(index=False)
        if context.is_authorized(row.collector_id, codigo_jrv)
    ]

