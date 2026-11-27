"""Generate submissions from configured catalogs, with controllable error scenarios."""

from __future__ import annotations

import argparse
import random
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

from src.assignments import authorized_usernames_for_jrv, build_assignment_context
from src.config import AppConfig, load_config, validate_configuration
from src.data_loader import (
    candidate_vote_columns,
    load_assignments,
    load_candidates,
    load_collectors,
    load_master,
)


def _base_submission(
    sequence: int,
    codigo_jrv: str,
    username: str,
    vote_columns: list[str],
    photo_reference: str,
    rng: random.Random,
) -> dict:
    candidate_votes = {column: rng.randint(25, 95) for column in vote_columns}
    blancos, nulos = rng.randint(0, 8), rng.randint(0, 8)
    total = sum(candidate_votes.values()) + blancos + nulos
    sent_at = datetime(2026, 8, 30, 17, 30) + timedelta(minutes=sequence * 3)
    return {
        "submission_id": f"SIM-{sequence:04d}",
        "codigo_jrv": codigo_jrv,
        "numero_acta": f"ACT-{sequence:05d}",
        "numero_control": f"CTRL-{100000 + sequence}",
        **candidate_votes,
        "votos_blancos": blancos,
        "votos_nulos": nulos,
        "total_sufragantes": total,
        "foto_acta": photo_reference,
        "observacion_delegado": "",
        "usuario_recolector": username,
        "fecha_envio": sent_at.date().isoformat(),
        "hora_envio": sent_at.time().isoformat(),
    }


def _choose_valid_username(
    codigo_jrv: str,
    collectors: pd.DataFrame,
    assignment_context,
    sequence: int,
    check_assignments: bool,
) -> str:
    active_users = collectors.loc[collectors["activo"], "usuario"].tolist()
    allowed = authorized_usernames_for_jrv(codigo_jrv, collectors, assignment_context)
    choices = allowed if check_assignments else active_users
    if not choices:
        raise ValueError(f"No existe un recolector activo autorizado para {codigo_jrv}")
    return choices[(sequence - 1) % len(choices)]


def _choose_unauthorized_username(
    codigo_jrv: str, collectors: pd.DataFrame, assignment_context
) -> str:
    allowed = set(authorized_usernames_for_jrv(codigo_jrv, collectors, assignment_context))
    alternatives = collectors.loc[
        collectors["activo"] & ~collectors["usuario"].isin(allowed), "usuario"
    ].tolist()
    if not alternatives:
        raise ValueError(
            f"No existe un recolector activo fuera de asignación para {codigo_jrv}"
        )
    return alternatives[0]


def generate_submissions(
    master: pd.DataFrame,
    candidates: pd.DataFrame,
    collectors: pd.DataFrame,
    assignments: pd.DataFrame,
    *,
    photo_reference: str,
    check_assignments: bool = True,
    pending: int = 5,
    observed: int = 3,
    duplicates: int = 2,
    invalid_assignment: int = 0,
    unknown_collector: int = 0,
    unknown_jrv: int = 1,
    seed: int = 2026,
) -> pd.DataFrame:
    """Generate data for any number of configured JRV, candidates and collectors."""
    active = master.loc[master["activa"]].reset_index(drop=True)
    scenario_counts = [
        pending, observed, duplicates, invalid_assignment, unknown_collector, unknown_jrv
    ]
    if min(scenario_counts) < 0:
        raise ValueError("Los conteos de escenarios no pueden ser negativos")
    master_scenarios = pending + observed + duplicates + invalid_assignment + unknown_collector
    if master_scenarios > len(active):
        raise ValueError("Los escenarios exceden la cantidad de JRV activas")
    if candidates.loc[candidates["activo"]].empty:
        raise ValueError("Se requiere al menos un candidato activo")
    if collectors.loc[collectors["activo"]].empty:
        raise ValueError("Se requiere al menos un recolector activo")

    rng = random.Random(seed)
    shuffled_codes = active["codigo_jrv"].tolist()
    rng.shuffle(shuffled_codes)
    cursor = 0

    def take(count: int) -> list[str]:
        nonlocal cursor
        values = shuffled_codes[cursor : cursor + count]
        cursor += count
        return values

    pending_codes = set(take(pending))
    observed_list = take(observed)
    observed_codes = set(observed_list)
    duplicate_codes = set(take(duplicates))
    invalid_assignment_codes = set(take(invalid_assignment))
    unknown_collector_codes = set(take(unknown_collector))
    vote_columns = candidate_vote_columns(candidates)
    assignment_context = build_assignment_context(master, collectors, assignments)
    rows: list[dict] = []
    sequence = 1

    for junta in active.itertuples(index=False):
        code = junta.codigo_jrv
        if code in pending_codes:
            continue
        if code in unknown_collector_codes:
            username = f"usuario_no_registrado_{sequence:02d}"
        elif code in invalid_assignment_codes:
            username = _choose_unauthorized_username(code, collectors, assignment_context)
        else:
            username = _choose_valid_username(
                code, collectors, assignment_context, sequence, check_assignments
            )
        record = _base_submission(
            sequence, code, username, vote_columns, photo_reference, rng
        )
        sequence += 1
        if code in observed_codes:
            error_kind = observed_list.index(code) % 3
            if error_kind == 0:
                record["total_sufragantes"] += 4
                record["observacion_delegado"] = "Revisar diferencia de suma"
            elif error_kind == 1:
                record["foto_acta"] = ""
                record["observacion_delegado"] = "Foto pendiente"
            else:
                record[vote_columns[0]] = -3
                record["total_sufragantes"] = (
                    sum(record[column] for column in vote_columns)
                    + record["votos_blancos"]
                    + record["votos_nulos"]
                )
                record["observacion_delegado"] = "Valor digitado para prueba"
        rows.append(record)
        if code in duplicate_codes:
            duplicate = record.copy()
            duplicate["submission_id"] = f"SIM-{sequence:04d}"
            duplicate["numero_acta"] = f"ACT-{sequence:05d}"
            duplicate["numero_control"] = f"CTRL-{100000 + sequence}"
            sent_at = datetime.fromisoformat(
                f"{duplicate['fecha_envio']}T{duplicate['hora_envio']}"
            ) + timedelta(minutes=7)
            duplicate["fecha_envio"] = sent_at.date().isoformat()
            duplicate["hora_envio"] = sent_at.time().isoformat()
            duplicate[vote_columns[0]] += 1
            if len(vote_columns) > 1:
                duplicate[vote_columns[1]] -= 1
            else:
                duplicate["total_sufragantes"] += 1
            rows.append(duplicate)
            sequence += 1

    fallback_user = collectors.loc[collectors["activo"], "usuario"].iloc[0]
    for _ in range(unknown_jrv):
        record = _base_submission(
            sequence,
            f"JRV-INEXISTENTE-{sequence:03d}",
            fallback_user,
            vote_columns,
            photo_reference,
            rng,
        )
        record["observacion_delegado"] = "Código no incluido en el catálogo"
        rows.append(record)
        sequence += 1

    columns = [
        "submission_id", "codigo_jrv", "numero_acta", "numero_control",
        *vote_columns, "votos_blancos", "votos_nulos", "total_sufragantes",
        "foto_acta", "observacion_delegado", "usuario_recolector",
        "fecha_envio", "hora_envio",
    ]
    return pd.DataFrame(rows, columns=columns)


def load_simulation_catalogs(config: AppConfig) -> tuple[pd.DataFrame, ...]:
    candidates = load_candidates(config.data_path("candidates"))
    master = load_master(config.data_path("jrv"))
    collectors = load_collectors(config.data_path("collectors"))
    assignments = load_assignments(config.data_path("assignments"))
    validate_configuration(config, candidates, master, collectors, assignments)
    return master, candidates, collectors, assignments


def write_simulation(
    config_path: Path,
    *,
    pending: int,
    observed: int,
    duplicates: int,
    invalid_assignment: int,
    unknown_collector: int,
    unknown_jrv: int,
    seed: int,
) -> Path:
    config = load_config(config_path)
    master, candidates, collectors, assignments = load_simulation_catalogs(config)
    submissions = generate_submissions(
        master, candidates, collectors, assignments,
        photo_reference=config.data.mock_photo,
        check_assignments=config.validation.check_collector_assignment,
        pending=pending, observed=observed, duplicates=duplicates,
        invalid_assignment=invalid_assignment, unknown_collector=unknown_collector,
        unknown_jrv=unknown_jrv, seed=seed,
    )
    output_path = config.data_path("submissions")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    submissions.to_csv(output_path, index=False)
    return output_path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("config/election.yaml"))
    parser.add_argument("--pending", type=int, default=5)
    parser.add_argument("--observed", type=int, default=3)
    parser.add_argument("--duplicates", type=int, default=2)
    parser.add_argument("--invalid-assignment", type=int, default=0)
    parser.add_argument("--unknown-collector", type=int, default=0)
    parser.add_argument("--unknown-jrv", type=int, default=1)
    parser.add_argument("--seed", type=int, default=2026)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    output = write_simulation(
        args.config, pending=args.pending, observed=args.observed,
        duplicates=args.duplicates, invalid_assignment=args.invalid_assignment,
        unknown_collector=args.unknown_collector, unknown_jrv=args.unknown_jrv,
        seed=args.seed,
    )
    print(f"Submissions generados: {output}")


if __name__ == "__main__":
    main()

