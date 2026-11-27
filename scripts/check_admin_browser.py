"""Run an isolated administrative browser check; never writes production state.

Install Playwright separately and use an installed Chromium browser or
`python -m playwright install chromium`. See docs/pruebas_administracion.md.
"""
import argparse
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import tempfile
import time
from uuid import NAMESPACE_URL, uuid5

import pandas as pd
import requests
import yaml
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--browser-executable', default=shutil.which('chromium') or shutil.which('chromium-browser'))
parser.add_argument('--screenshot', type=Path)
options = parser.parse_args()
with socket.socket() as listener:
    listener.bind(('127.0.0.1', 0))
    port = listener.getsockname()[1]
base_url = f'http://127.0.0.1:{port}'

with tempfile.TemporaryDirectory(prefix='urnivo-browser-') as temporary:
    folder = Path(temporary)
    config_folder = folder / 'config'
    config_folder.mkdir()
    config = yaml.safe_load((ROOT / 'config/election.yaml').read_text())
    config['system'] = {'mode': 'SIMULATION', 'data_source': 'csv'}
    # This browser scenario explicitly exercises the optional register editor.
    config['validation']['check_reference_register'] = True
    config['kobo']['enabled'] = False
    for name, value in config['data'].items():
        config['data'][name] = str(ROOT / value)
    source_path = folder / 'rows.csv'
    state_path = folder / 'state.json'
    config['data']['submissions'] = str(source_path)
    config_path = config_folder / 'election.yaml'
    config_path.write_text(yaml.safe_dump(config))
    row = dict(submission_id='1', codigo_jrv='EJM-R01-J001-M', numero_acta='PRUEBA-1', numero_control='CTRL-1',
               votos_blancos=2, votos_nulos=1, total_sufragantes=10, foto_acta='data/mock_actas/acta_simulada.svg',
               observacion_delegado='', usuario_recolector='delegado_norte', fecha_envio='2026-11-09', hora_envio='18:30:00')
    row.update({f'votos_candidato_{index:02d}': index + 9 for index in range(1, 10)})
    pd.DataFrame([row]).to_csv(source_path, index=False)
    original = source_path.read_bytes()
    password = secrets.token_urlsafe(24)
    environment = {**os.environ, 'ELECTION_CONFIG': str(config_path), 'URNIVO_ADMIN_STORE_PATH': str(state_path),
                   'URNIVO_ADMIN_USERNAME': 'browser-test', 'URNIVO_ADMIN_PASSWORD': password}
    log = (folder / 'server.log').open('w')
    process = subprocess.Popen([str(ROOT / '.venv/bin/python'), '-m', 'streamlit', 'run', 'app.py',
                                '--server.address=127.0.0.1', f'--server.port={port}', '--server.headless=true',
                                '--browser.gatherUsageStats=false'], cwd=ROOT, env=environment, stdout=log, stderr=subprocess.STDOUT)
    try:
        for _ in range(60):
            try:
                if requests.get(base_url + '/_stcore/health', timeout=1).ok:
                    break
            except requests.RequestException:
                pass
            time.sleep(.3)
        else:
            raise RuntimeError('Test server did not start')
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=options.browser_executable, headless=True,
                                                 args=['--no-sandbox', '--disable-dev-shm-usage'])
            page = browser.new_page(viewport={'width': 1440, 'height': 1100})
            page.set_default_timeout(20000)
            def settled():
                page.wait_for_timeout(200)
                if page.locator('[data-test-script-state]').count():
                    page.wait_for_function("document.querySelector('[data-test-script-state]').getAttribute('data-test-script-state') === 'notRunning'")
                else:
                    page.wait_for_timeout(1200)
            page.goto(base_url)
            page.get_by_label('Usuario', exact=True).fill('browser-test')
            page.get_by_label('Contraseña', exact=True).fill(password)
            page.get_by_role('button', name='Entrar', exact=True).click()
            page.get_by_role('tab', name='📋 RECOLECCIÓN Y CONTROL', exact=True).click()
            page.get_by_role('tab', name='🚨 Alertas de actas', exact=True).click()
            page.get_by_role('button', name='Corregir acta seleccionada', exact=True).click()
            dialog = page.get_by_role('dialog')
            dialog.wait_for()
            dialog.get_by_text('Editar acta completa', exact=True).click()
            dialog.get_by_text('Padrón de referencia y ausentes (opcional)', exact=True).click()
            def number(container, label, value):
                field = container.get_by_label(label, exact=True)
                field.fill(str(value))
                field.press('Enter')
                settled()
            number(dialog, 'Sufragantes (firmas / huellas)', 129)
            number(dialog, 'Ausentes', 221)
            dialog.get_by_label('Motivo de la corrección', exact=True).fill('Firmas cotejadas con la foto de prueba')
            dialog.get_by_role('button', name='Guardar acta', exact=True).click()
            dialog.wait_for(state='hidden')
            def state():
                return next(iter(json.loads(state_path.read_text())['elections'].values()))
            assert state()['history'][-1]['after']['values']['total_sufragantes'] == 129
            assert source_path.read_bytes() == original
            print('Browser: correction from alert dialog passed', flush=True)
            page.get_by_role('tab', name='⚙️ GESTIÓN ADMINISTRATIVA', exact=True).click()
            page.get_by_role('tab', name='Actas y alertas', exact=True).click()
            page.get_by_text('Todas las actas', exact=True).click()
            page.get_by_text('Editar acta completa', exact=True).click()
            page.get_by_text('Padrón de referencia y ausentes (opcional)', exact=True).click()
            candidate = pd.read_csv(ROOT / 'data/candidatos.csv').sort_values('orden').iloc[0]
            number(page, f"{candidate['nombre']} · {candidate['lista']}", 11)
            number(page, 'Sufragantes (firmas / huellas)', 130)
            number(page, 'Ausentes', 220)
            page.get_by_label('Motivo de la corrección', exact=True).fill('Voto corregido en prueba')
            page.get_by_role('button', name='Guardar acta', exact=True).click()
            page.get_by_text('Cambio guardado. Resultados y alertas recalculados.', exact=True).wait_for()
            assert state()['history'][-1]['after']['values']['votos_candidato_01'] == 11
            print('Browser: candidate correction passed', flush=True)
            second = {**row, 'submission_id': '2', 'numero_acta': 'PRUEBA-2', 'numero_control': 'CTRL-2',
                      'votos_candidato_01': 12, 'total_sufragantes': 131, 'hora_envio': '18:31:00'}
            pd.DataFrame([row, second]).to_csv(source_path, index=False)
            with_duplicates = source_path.read_bytes()
            page.get_by_text('Con alertas', exact=True).click()
            page.get_by_text('Todas las actas', exact=True).click()
            page.wait_for_timeout(1500)
            page.get_by_role('tab', name='Resolver duplicados', exact=True).click()
            selector = page.get_by_test_id('stSelectbox').filter(has=page.get_by_text('Envío que debe representar a esta JRV', exact=True)).get_by_role('combobox')
            settled()
            selector.click()
            page.get_by_role('option').last.click()
            page.get_by_label('Motivo de la resolución', exact=True).fill('Segunda foto correcta en prueba')
            page.get_by_label('Motivo de la resolución', exact=True).press('Tab')
            settled()
            page.get_by_role('button', name='Revisar resolución', exact=True).click()
            settled()
            page.get_by_role('button', name='Guardar resolución revisada', exact=True).click()
            page.get_by_text('Cambio guardado. Resultados y alertas recalculados.', exact=True).wait_for()
            namespace = config['election']['id'] + ':SIMULATION:csv:rows.csv'
            assert state()['decisions'][row['codigo_jrv']]['selected'] == str(uuid5(NAMESPACE_URL, namespace + ':2'))
            settled()
            print('Browser: duplicate selection passed', flush=True)
            page.get_by_role('tab', name='Historial y reversiones', exact=True).click()
            page.get_by_label('Motivo de la reversión', exact=True).fill('Revertir selección de prueba')
            page.get_by_label('Motivo de la reversión', exact=True).press('Tab')
            settled()
            page.get_by_role('button', name='Revisar reversión', exact=True).click()
            settled()
            page.get_by_role('button', name='Guardar reversión revisada', exact=True).click()
            page.get_by_text('Cambio guardado. Resultados y alertas recalculados.', exact=True).wait_for()
            assert not state()['decisions']
            assert source_path.read_bytes() == with_duplicates
            assert not page.get_by_test_id('stException').count()
            if options.screenshot:
                page.get_by_role('tab', name='Actas y alertas', exact=True).click()
                page.screenshot(path=str(options.screenshot), full_page=True)
            print(json.dumps({'browser': 'Chromium', 'passed': ['login', 'alert dialog editing', 'single-click save',
                              'candidate editing', 'duplicate selection', 'selection reversal', 'original source preserved'],
                              'history_events': len(state()['history'])}))
            browser.close()
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        log.close()
