"""Gera uma prévia UAU de clínica a partir de um JSON de configuração.

Uso: python gerar_uau.py clinicamtg/config.json
Lê previas/_uau/clinica.html, troca os {{CHAVES}} e grava previas/<slug>/index.html.
O config tem "texto" (chaves simples) e "dados" (objeto JS embutido na página).
"""
import json
import sys
from pathlib import Path

base = Path(__file__).parent
cfg_path = base.parent / sys.argv[1]
cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
html = (base / "clinica.html").read_text(encoding="utf-8")
for k, v in cfg["texto"].items():
    html = html.replace("{{" + k + "}}", v)
html = html.replace("{{DADOS_JSON}}", json.dumps(cfg["dados"], ensure_ascii=False))
restam = sorted({p.split("}}")[0] for p in html.split("{{")[1:]})
if restam:
    sys.exit("faltam chaves: " + ", ".join(restam))
(cfg_path.parent / "index.html").write_text(html, encoding="utf-8")
print("ok", cfg_path.parent / "index.html")
