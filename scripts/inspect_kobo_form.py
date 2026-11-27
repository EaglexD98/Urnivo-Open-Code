"""Print safe Kobo form fields and compare them with the configured election."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import load_config
from src.data_loader import load_candidates
from src.kobo_client import KoboClient, KoboError
from src.kobo_schema import extract_kobo_fields, validate_kobo_schema
from src.token_loader import KoboTokenError, load_kobo_token


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="config/election.yaml")
    args = parser.parse_args()
    try:
        config = load_config(Path(args.config))
        if not config.kobo.asset_uid:
            raise ValueError("Configure kobo.asset_uid antes de inspeccionar el formulario")
        token = load_kobo_token(
            env_name=config.kobo.api_token_env,
            local_file=config.kobo_token_path(),
        )
        client = KoboClient(
            server=config.kobo.server, token=token,
            asset_uid=config.kobo.asset_uid,
            timeout_seconds=config.kobo.timeout_seconds,
        )
        asset = client.fetch_asset()
        fields = extract_kobo_fields(asset)
        print("Field name | type | label")
        for field in fields.itertuples(index=False):
            print(f"{field.name} | {field.type} | {field.label}")
        candidates = load_candidates(config.data_path("candidates"))
        report = validate_kobo_schema(fields, candidates, config.kobo.field_mapping)
        print("\nSchema validation")
        print(report.as_text())
        return 0 if report.ok else 2
    except (KoboError, KoboTokenError, ValueError, OSError) as error:
        print(f"Kobo schema inspection: ERROR — {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
