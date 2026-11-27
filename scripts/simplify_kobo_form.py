"""Prepare, or explicitly publish, the simplified veedor form on the same asset.

Form maintenance is separate from the application's read-only Kobo client.
No submissions or permissions are changed.
"""
from __future__ import annotations

import argparse
import copy
from datetime import datetime
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.generate_kobo_xlsform import REPORT_CODE_CALCULATION, build_survey
from src.config import load_config
from src.data_loader import load_candidates, load_master
from src.kobo_schema import extract_kobo_fields, validate_kobo_schema
from src.kobo_source import build_kobo_client


def simplified_content(asset, candidates):
    content = copy.deepcopy(asset["content"])
    if content.get("translations") != [None]:
        raise ValueError("Revise manualmente las traducciones antes de publicar.")
    existing = {row["name"]: row for row in content["survey"] if row.get("name")}
    desired_rows = build_survey(candidates).to_dict("records")
    unknown = set(existing) - {row["name"] for row in desired_rows} - {"ausentes", "numero_acta", "numero_control"}
    if unknown:
        raise ValueError("Hay preguntas adicionales que requieren revisión: " + ", ".join(sorted(unknown)))
    endings = iter(row for row in content["survey"] if row["type"] == "end_group")
    survey = []
    for desired in desired_rows:
        name = desired["name"]
        row = copy.deepcopy(existing.get(name, {})) if name else copy.deepcopy(next(endings))
        for key, value in desired.items():
            if key in {"label", "hint"}:
                row[key] = [value]
            elif key == "type":
                if value.startswith("select_one "):
                    row[key] = "select_one"
                    row["select_from_list_name"] = value.split(maxsplit=1)[1]
                else:
                    row[key] = value.replace(" ", "_")
            elif key == "required":
                if value:
                    row[key] = value == "yes"
                else:
                    row.pop(key, None)
            elif value:
                row[key] = value
            else:
                row.pop(key, None)
        survey.append(row)
    content["survey"] = survey
    assert content["choices"] == asset["content"]["choices"]
    assert content["settings"] == asset["content"]["settings"]
    for row in survey:
        if row.get("name") in existing:
            assert row.get("$xpath") == existing[row["name"]].get("$xpath")
    return content


def check_content(asset, candidates, master):
    schema = validate_kobo_schema(extract_kobo_fields(asset), candidates)
    if not schema.ok:
        raise ValueError(schema.as_text())
    questions = {row.get("name"): row for row in asset["content"]["survey"]}
    if "ausentes" in questions or "electores" in questions:
        raise ValueError("El formulario todavía pide ausentes o electores.")
    if "numero_acta" in questions or "numero_control" in questions:
        raise ValueError("El formulario todavía pide número de acta o de control.")
    if questions["codigo_reporte"].get("calculation") != REPORT_CODE_CALCULATION:
        raise ValueError("El código de reporte no es automático.")
    expected = set(master.loc[master.activa, "codigo_jrv"])
    actual = {row["name"] for row in asset["content"]["choices"] if row["list_name"] == "jrv_ejemplo"}
    if actual != expected:
        raise ValueError("Las mesas no coinciden con el catálogo.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--asset-backup", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    config = load_config(ROOT / "config/election.production.yaml")
    candidates = load_candidates(config.data_path("candidates"))
    master = load_master(config.data_path("jrv"))
    baseline = json.loads(args.asset_backup.read_text())
    if baseline["uid"] != config.kobo.asset_uid:
        raise ValueError("El respaldo pertenece a otro formulario.")
    content = simplified_content(baseline, candidates)
    check_content({"content": content}, candidates, master)
    folder = args.asset_backup.parent
    prepared = folder / "simplified_content.json"
    prepared.write_text(json.dumps(content, ensure_ascii=False, indent=2))
    prepared.chmod(0o600)
    print("Preparado: 25 mesas, 9 candidatos, código automático, sin ausentes ni electores.", flush=True)
    if not args.apply:
        print("No se ha modificado Kobo. Propuesta:", prepared)
        return

    client = build_kobo_client(config)
    current = client.fetch_asset()
    if current["version_id"] != baseline["version_id"] or current["content"] != baseline["content"]:
        raise ValueError("El formulario cambió desde la revisión. No se publica.")
    if current.get("deployment__submission_count") != 0:
        raise ValueError("El formulario ya tiene respuestas. Revise la migración antes de publicar.")
    if current.get("deployed_version_id") != current["version_id"]:
        raise ValueError("Hay cambios anteriores sin publicar. No se sustituyen.")
    endpoint = f"{config.kobo.server}/api/v2/assets/{config.kobo.asset_uid}/"
    response = client.session.patch(endpoint, json={"content": content}, timeout=45)
    if not response.ok:
        raise RuntimeError(f"No se pudo guardar el formulario: HTTP {response.status_code}")
    updated = client.fetch_asset()
    check_content(updated, candidates, master)
    if updated.get("permissions") != current.get("permissions"):
        raise RuntimeError("Los permisos no coinciden con el respaldo; revise antes de desplegar.")
    print("Borrador guardado y verificado. Publicando esa versión…", flush=True)
    response = client.session.patch(endpoint + "deployment/", json={"active": True, "version_id": updated["version_id"]}, timeout=90)
    if not response.ok:
        raise RuntimeError(f"Kobo no confirmó el despliegue: HTTP {response.status_code}. El borrador está guardado.")
    final = client.fetch_asset()
    check_content(final, candidates, master)
    if not final.get("deployment__active") or final.get("deployed_version_id") != updated["version_id"]:
        raise RuntimeError("El despliegue no coincide con la versión preparada.")
    if final.get("deployment__submission_count") != 0 or final.get("permissions") != current.get("permissions"):
        raise RuntimeError("Revise el número de respuestas o los permisos tras publicar.")
    receipt = folder / ("published_" + datetime.now().strftime("%Y%m%d_%H%M%S") + ".json")
    receipt.write_text(json.dumps(final, ensure_ascii=False, indent=2))
    receipt.chmod(0o600)
    print(json.dumps({"uid": final["uid"], "active": True, "deployed_version_id": final["deployed_version_id"],
                      "submissions": final["deployment__submission_count"], "permissions_unchanged": True,
                      "published_backup": str(receipt)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
