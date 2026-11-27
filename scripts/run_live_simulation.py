#!/usr/bin/env python3
"""Inject valid simulated JRV submissions progressively into a separate CSV."""

from __future__ import annotations

import argparse
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Callable

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import load_config  # noqa: E402
from src.simulator import generate_submissions, load_simulation_catalogs  # noqa: E402


def write_csv_atomic(frame: pd.DataFrame, output: Path) -> None:
    """Replace the live data snapshot atomically so Streamlit never reads half a CSV."""
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.tmp")
    frame.to_csv(temporary, index=False)
    os.replace(temporary, output)


def run_live_simulation(
    config_path: Path,
    *,
    duration_seconds: float = 120,
    seed: int = 2026,
    sleep_fn: Callable[[float], None] = time.sleep,
    progress_fn: Callable[[str], None] = print,
) -> Path:
    """Start empty and inject every active JRV as a valid, authorized submission."""
    if duration_seconds < 0:
        raise ValueError("duration_seconds no puede ser negativo")
    config = load_config(config_path)
    master, candidates, collectors, assignments = load_simulation_catalogs(config)
    submissions = generate_submissions(
        master,
        candidates,
        collectors,
        assignments,
        photo_reference=config.data.mock_photo,
        check_assignments=config.validation.check_collector_assignment,
        pending=0,
        observed=0,
        duplicates=0,
        invalid_assignment=0,
        unknown_collector=0,
        unknown_jrv=0,
        seed=seed,
    )
    output = config.data_path("submissions")
    write_csv_atomic(submissions.iloc[0:0], output)
    total = len(submissions)
    interval = duration_seconds / total if total else 0
    progress_fn(f"Demostración iniciada: 0/{total} JRV recibidas")

    for index in range(total):
        if interval:
            sleep_fn(interval)
        visible = submissions.iloc[: index + 1].copy()
        sent_at = datetime.now().astimezone()
        visible.loc[visible.index[-1], "fecha_envio"] = sent_at.date().isoformat()
        visible.loc[visible.index[-1], "hora_envio"] = sent_at.time().replace(microsecond=0).isoformat()
        # Conservar las horas ya publicadas en el siguiente snapshot.
        submissions.loc[visible.index[-1], "fecha_envio"] = visible.iloc[-1]["fecha_envio"]
        submissions.loc[visible.index[-1], "hora_envio"] = visible.iloc[-1]["hora_envio"]
        write_csv_atomic(visible, output)
        progress_fn(
            f"Acta recibida {index + 1}/{total}: "
            f"{visible.iloc[-1]['codigo_jrv']}"
        )

    progress_fn(f"Demostración finalizada: {total}/{total} JRV válidas")
    return output


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config", type=Path, default=Path("config/election.live_demo.yaml")
    )
    parser.add_argument("--duration-seconds", type=float, default=120)
    parser.add_argument("--seed", type=int, default=2026)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    run_live_simulation(
        args.config, duration_seconds=args.duration_seconds, seed=args.seed
    )


if __name__ == "__main__":
    main()
