"""Gera a prévia de site para barbearias e salões a partir do lead (banco + Google).

Uso (na pasta previas/):
  python gerar_previa.py 432                          # lead #432: dados do banco + Google
  python gerar_previa.py 432 --logo-print print.jpg   # recorta a logo do print do perfil do WhatsApp
  python gerar_previa.py 432 --logo logo.png          # usa um arquivo de logo pronto
  python gerar_previa.py 432 --publicar               # também faz commit e push (GitHub Pages)

Dados extras do cliente (opcional) em previas/<slug>/dados.json, por exemplo:
  {"servicos": [{"nome": "Corte", "preco": 48, "min": 45, "desc": "..."}],
   "destaque": {"tipo": "assinatura", "titulo": "Assinatura da Barbearia", "valor": 99.90,
                "preco": "a partir de R$ 99,90", "periodo": "por mês", "itens": ["Cortes ilimitados"]},
   "agendaExterna": {"nome": "AppBarber", "url": "https://..."},
   "profissionais": [{"nome": "Bruno", "papel": "Barbeiro"}], "fotos": ["foto1.jpg"],
   "comodidades": ["Wi-Fi", "Estacionamento"], "pagamento": "dinheiro, cartão e PIX", "tema": "barbearia"}

Tudo o que não vier de dado real fica marcado como exemplo na página.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

import requests
from dotenv import load_dotenv

try:
    sys.stdout.reconfigure(encoding="utf-8")
except AttributeError:
    pass

PASTA = Path(__file__).parent
MODELO = PASTA / "_modelo" / "barbearia-salao.html"
load_dotenv(PASTA.parent / ".env")
URL, CHAVE = os.environ["SUPABASE_URL"], os.environ.get("SUPABASE_SECRET_KEY") or os.environ["SUPABASE_SERVICE_KEY"]
GOOGLE = os.environ["GOOGLE_PLACES_API_KEY"]
JUAN = "5521984980723"
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
DIAS = ["Domingo", "Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado"]

SERVICOS_PADRAO = {
    "barbearia": [("Corte", 40, 40, "Na tesoura ou na máquina, com acabamento."), ("Barba", 30, 30, "Toalha quente e navalha."),
                  ("Corte e barba", 65, 70, "O combo completo."), ("Pigmentação", 30, 20, "Disfarça falhas no cabelo ou na barba."),
                  ("Sobrancelha", 15, 10, "Alinhamento na navalha."), ("Platinado", 120, 90, "Descoloração com tratamento.")],
    "estetica": [("Limpeza de pele", 120, 60, "Limpeza profunda com hidratação."), ("Design de sobrancelha", 40, 30, "Desenho que valoriza o seu rosto."),
                 ("Massagem relaxante", 110, 60, "Alivia a tensão e relaxa."), ("Depilação", 60, 45, "Com cuidado e acabamento."),
                 ("Drenagem linfática", 130, 60, "Ajuda a reduzir o inchaço."), ("Peeling", 150, 45, "Renova a pele, com avaliação antes.")],
    "salao": [("Escova", 50, 45, "Escova modelada."), ("Corte feminino", 60, 45, "Corte com finalização."),
              ("Hidratação", 70, 60, "Tratamento para os fios."), ("Coloração", 120, 90, "Cor e retoque."),
              ("Progressiva", 180, 150, "Alisamento com tratamento."), ("Manicure e pedicure", 45, 60, "Mãos e pés.")],
}


def norm(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", (t or "").lower()) if unicodedata.category(c) != "Mn")


def slugify(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", norm(t))


def lead_do_banco(lead_id: int) -> dict:
    h = {"apikey": CHAVE, "Authorization": "Bearer " + CHAVE}
    r = requests.get(f"{URL}/rest/v1/leads?id=eq.{lead_id}&select=*", headers=h, timeout=30).json()
    if not r:
        sys.exit(f"Lead #{lead_id} não encontrado.")
    return r[0]


def google(place_id: str) -> dict:
    campos = "displayName,formattedAddress,rating,userRatingCount,regularOpeningHours,reviews,googleMapsUri,nationalPhoneNumber"
    r = requests.get(f"https://places.googleapis.com/v1/places/{place_id}",
                     headers={"X-Goog-Api-Key": GOOGLE, "X-Goog-FieldMask": campos, "X-Goog-LanguageCode": "pt-BR"}, timeout=30)
    r.raise_for_status()
    return r.json()


def horarios(g: dict) -> dict[int, list[float]]:
    out: dict[int, list[float]] = {}
    for p in (g.get("regularOpeningHours") or {}).get("periods", []):
        a, f = p.get("open", {}), p.get("close", {})
        if "day" not in a:
            continue
        ini = a.get("hour", 0) + a.get("minute", 0) / 60
        fim = (f.get("hour", 23) + f.get("minute", 0) / 60) if f else 23
        if a["day"] in out:  # dia com intervalo: junta do primeiro início ao último fim
            out[a["day"]] = [min(out[a["day"]][0], ini), max(out[a["day"]][1], fim)]
        else:
            out[a["day"]] = [ini, fim]
    return out


def h_txt(h: float) -> str:
    hh, mm = int(h), round((h - int(h)) * 60)
    return f"{hh}h{mm:02d}" if mm else f"{hh}h"


def grupos_horario(hs: dict[int, list[float]]) -> list[dict]:
    ordem, grupos = [1, 2, 3, 4, 5, 6, 0], []
    for d in ordem:
        txt = f"{h_txt(hs[d][0])} às {h_txt(hs[d][1])}" if d in hs else "Fechado"
        if grupos and grupos[-1]["texto"] == txt:
            grupos[-1]["d"].append(d)
        else:
            grupos.append({"texto": txt, "d": [d], "fechado": d not in hs})
    for g in grupos:
        ds = g.pop("d")
        nomes = [DIAS[x].lower() if i else DIAS[x] for i, x in enumerate(ds)]
        g["dias"] = nomes[0] if len(ds) == 1 else (f"{nomes[0]} e {nomes[1]}" if len(ds) == 2 else f"{nomes[0]} a {nomes[-1]}")
    return grupos


def reviews(g: dict) -> list[dict]:
    out = []
    for r in g.get("reviews") or []:
        txt = ((r.get("text") or {}).get("text") or "").strip().replace("\n", " ")
        if (r.get("rating") or 0) < 4 or len(txt) < 30:
            continue
        if len(txt) > 200:
            txt = txt[:200].rsplit(" ", 1)[0] + "…"
        nome = ((r.get("authorAttribution") or {}).get("displayName") or "Cliente").split()
        autor = nome[0] + (f" {nome[-1][0]}." if len(nome) > 1 else "")
        out.append({"nota": int(r["rating"]), "texto": txt, "autor": autor, "quando": r.get("relativePublishTimeDescription", "")})
    return out[:3]


def dominio_livre(base: str, tema: str) -> tuple[str, bool]:
    sufixo = "barbearia" if tema == "barbearia" else "salao"
    for cand in [base, base + sufixo, sufixo + base]:
        try:
            r = requests.get(f"https://rdap.registro.br/domain/{cand}.com.br", timeout=15)
            if r.status_code == 404:
                return cand + ".com.br", True
        except requests.RequestException:
            break
    return base + ".com.br", False


def preparar_logo(destino: Path, logo: str | None, logo_print: str | None) -> bool:
    if logo:
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", logo, "-vf", "scale=480:480:force_original_aspect_ratio=decrease", str(destino)], check=True)
        return True
    if logo_print:
        # print do perfil do WhatsApp: a foto redonda fica no centro, a ~21% da altura, com raio de ~15% da largura
        sz = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "csv=p=0", logo_print],
                            capture_output=True, text=True, check=True).stdout.strip().split(",")
        w, h = int(sz[0]), int(sz[1])
        r = int(w * 0.153)
        cx, cy = w // 2, int(h * 0.211) if h / w > 1.6 else int(h * 0.26)
        filtro = (f"crop={2*r}:{2*r}:{cx-r}:{cy-r},scale=480:480:flags=lanczos,format=rgba,"
                  "geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='if(lte(hypot(X-240,Y-240),238),255,0)'")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", logo_print, "-vf", filtro, str(destino)], check=True)
        return True
    return destino.exists()


def montar(lead: dict, g: dict, extra: dict, tem_logo: bool) -> tuple[dict, str]:
    tema = extra.get("tema") or ("salao" if lead.get("nicho") in ("salao", "estetica") else "barbearia")
    nome = extra.get("nome") or (g.get("displayName") or {}).get("text") or lead["nome"]
    nome = re.sub(r"^[^\wÀ-ÿ]+", "", nome).strip()  # tira emoji e símbolos do começo ("👉 Studio Lessa")
    curto = re.split(r"\s[|–-]\s|,", nome)[0].strip()
    bairro = lead.get("bairro") or lead.get("cidade") or ""
    slug = extra.get("slug") or slugify(re.sub(r"\b(barbearia|barber ?shop|salao de beleza|salão de beleza|studio)\b", "", curto, flags=re.I)) or slugify(curto)
    dominio, livre = dominio_livre(slug, tema)
    hs = horarios(g) or {d: [9, 19] for d in range(1, 7)}
    servs_extra = extra.get("servicos")
    servicos = [{"id": f"s{i}", "nome": s["nome"], "preco": s["preco"], "min": s.get("min", 30), "desc": s.get("desc", "")} for i, s in enumerate(servs_extra)] if servs_extra else \
        [{"id": f"s{i}", "nome": n, "preco": p, "min": m, "desc": d} for i, (n, p, m, d) in enumerate(SERVICOS_PADRAO[extra.get("padrao") or tema])]
    destaque = extra.get("destaque")
    agenda = extra.get("agendaExterna")
    nota, n_av = g.get("rating") or lead.get("nota"), g.get("userRatingCount") or lead.get("avaliacoes") or 0
    ticket = next((s["preco"] for s in servicos if "corte" in norm(s["nome"]) or "escova" in norm(s["nome"])),
                  sorted(s["preco"] for s in servicos)[len(servicos) // 2])
    if agenda:
        situacao = f"Hoje o link de vocês é do aplicativo de agenda ({agenda['nome']}), e não um endereço no nome de vocês."
    elif lead.get("tipo_site") == "rede_social":
        situacao = "Hoje a ficha de vocês no Google leva só para a rede social: quem pesquisa não encontra uma página com serviços e preços."
    elif not lead.get("site"):
        situacao = f"Hoje a ficha de vocês no Google tem nota {f'{float(nota):.1f}'.replace('.', ',')} com {n_av} avaliações, mas não tem site."
    else:
        situacao = "Com site próprio, vocês ganham um endereço no próprio nome e o cliente agenda sozinho."
    ganhos = [
        ["🔎", "Aparece no Google", f"Quem pesquisa encontra <b>{dominio}</b> com serviços, preços e horários, antes mesmo de chamar."],
        ["📅", "Agenda que já usam" if agenda else "Agenda sem direct",
         f"O botão “Agendar” leva direto para o {agenda['nome']}. Nada muda para a equipe." if agenda else "O cliente escolhe serviço, dia e horário, e o pedido chega pronto no WhatsApp."],
        ["💬", "WhatsApp em 1 toque", "Botão fixo em todas as telas, com mensagem pronta."],
        ["⭐", destaque["titulo"] if destaque else "Avaliações em destaque",
         f"{destaque['titulo']} vira vitrine, com botão para o cliente." if destaque else f"As {n_av} avaliações do Google viram prova na hora de o cliente decidir."],
    ]
    inclui = [f"Site no domínio {dominio}", "Serviços, preços e horários de vocês",
              f"Botão para a agenda do {agenda['nome']} e para o WhatsApp" if agenda else "Agendamento que chega pronto no WhatsApp",
              "Google Meu Negócio ligado ao site", "Você aprova tudo antes de ir ao ar"]
    faq = ([[f"Vou perder o {agenda['nome']}?", "Não. O site leva o cliente para a agenda que vocês já usam."]] if agenda else
           [["Como o cliente agenda?", "Escolhe serviço, dia e horário no site, e o pedido chega no WhatsApp de vocês para confirmar."]]) + [
        ["E se eu quiser mudar um preço depois?", "É só me mandar uma mensagem. A atualização está incluída na manutenção."],
        ["As fotos e a logo ficam por minha conta?", "Você me manda o que tiver. Eu ajusto e posiciono tudo."],
        ["Dá para parcelar?", "Dá: no cartão, pela InfinitePay, com os juros da operadora (o valor exato aparece na hora de pagar)."],
    ]
    D = {
        "tema": tema, "nome": nome, "nomeCurto": curto, "rotulo": extra.get("rotulo") or ("Barbearia" if tema == "barbearia" else "Salão de beleza"), "cores": extra.get("cores"), "local": extra.get("local"),
        "iniciais": "".join(w[0] for w in curto.split()[:2]).upper(), "logo": "logo.png" if tem_logo else None,
        "dominio": dominio, "dominioLivre": livre, "nota": nota, "avaliacoes": n_av,
        "diasAbertos": len(hs), "horarios": {str(k): v for k, v in hs.items()}, "gruposHorario": grupos_horario(hs),
        "titulo": extra.get("titulo") or (f"Estilo e <span>respeito</span> em {bairro}" if tema == "barbearia" else f"Sua beleza em <span>boas mãos</span> em {bairro}"),
        "whatsapp": lead.get("telefone_usado") or "55" + re.sub(r"\D", "", lead.get("telefone") or ""),
        "juanWhatsapp": JUAN, "telefone": lead.get("telefone") or g.get("nationalPhoneNumber") or "",
        "servicos": servicos, "servicosReais": bool(servs_extra), "servicoInicial": extra.get("servicoInicial", 0),
        "destaque": destaque, "agendaExterna": agenda, "profissionais": extra.get("profissionais") or [],
        # o Google nem sempre devolve o texto das avaliações: dá para colocar à mão no dados.json (a partir de prints)
        "fotos": extra.get("fotos") or [], "reviews": extra.get("reviews") or reviews(g),
        "endereco": (lead.get("endereco") or g.get("formattedAddress", "")).replace(", Brazil", ""),
        "comodidades": extra.get("comodidades") or [], "pagamento": extra.get("pagamento"),
        "maps": g.get("googleMapsUri") or lead.get("maps_url"),
        "bairroCidade": ", ".join(dict.fromkeys(x for x in [bairro, lead.get("cidade")] if x)),
        "situacao": situacao, "ganhos": ganhos,
        "simulador": {"ticket": ticket, "assinatura": destaque.get("valor") if destaque and destaque.get("tipo") == "assinatura" else None},
        "oferta": {"preco": extra.get("preco", 500), "de": extra.get("de", 600), "manutencao": 50,
                   "promo": "Preço de lançamento · 5 primeiros clientes de dezembro", "inclui": inclui},
        "faq": faq,
    }
    return D, slug


def slug_padrao(lead: dict, g: dict) -> str:
    nome = re.sub(r"^[^\wÀ-ÿ]+", "", (g.get("displayName") or {}).get("text") or lead["nome"]).strip()
    curto = re.split(r"\s[|–-]\s|,", nome)[0].strip()
    sem_tipo = re.sub(r"\b(barbearia|barber ?shop|salao de beleza|salão de beleza|studio)\b", "", curto, flags=re.I)
    return slugify(sem_tipo) or slugify(curto)


def prints(pasta: Path) -> None:
    html = pasta / "index.html"
    mold = pasta / "_moldura.html"
    mold.write_text('<html><body style="margin:0;background:#000"><iframe src="index.html" style="width:390px;height:1700px;border:0"></iframe></body></html>', encoding="utf-8")
    perfil = Path(os.environ.get("TEMP", ".")) / f"edgeprev{int(time.time())}"
    subprocess.run([EDGE, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--user-data-dir={perfil}", "--window-size=1366,900",
                    "--virtual-time-budget=6000", f"--screenshot={pasta / 'desktop.png'}", html.as_uri()], capture_output=True)
    subprocess.run([EDGE, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--user-data-dir={perfil}2", "--force-device-scale-factor=2",
                    "--window-size=600,1700", "--virtual-time-budget=6000", f"--screenshot={pasta / '_cel.png'}", mold.as_uri()], capture_output=True)
    time.sleep(2)
    if (pasta / "_cel.png").exists():
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(pasta / "_cel.png"), "-vf", "crop=780:1640:0:0", str(pasta / "celular-1.png")])
        (pasta / "_cel.png").unlink()
    mold.unlink(missing_ok=True)


def main() -> None:
    ap = argparse.ArgumentParser(description="Gera a prévia de site para barbearia ou salão")
    ap.add_argument("lead", type=int)
    ap.add_argument("--logo")
    ap.add_argument("--logo-print")
    ap.add_argument("--slug")
    ap.add_argument("--publicar", action="store_true")
    a = ap.parse_args()

    lead = lead_do_banco(a.lead)
    g = google(lead["place_id"])
    slug = a.slug or slug_padrao(lead, g)
    pasta = PASTA / slug
    pasta.mkdir(exist_ok=True)
    extra = json.loads((pasta / "dados.json").read_text(encoding="utf-8")) if (pasta / "dados.json").exists() else {}
    extra["slug"] = slug
    tem_logo = preparar_logo(pasta / "logo.png", a.logo, a.logo_print)
    D, slug = montar(lead, g, extra, tem_logo)

    titulo = f"{D['nomeCurto']} · prévia do site"
    nota_txt = f"{float(D['nota'] or 0):.1f}".replace(".", ",")
    desc = f"Prévia do site ({D['nomeCurto']}): serviços, agendamento e nota {nota_txt} no Google. Feita por Juan Sued."
    html = MODELO.read_text(encoding="utf-8")
    html = (html.replace("__TITULO__", titulo).replace("__DESCRICAO__", desc)
                .replace("__OG_IMAGE__", f"https://juan-sued.github.io/previas/{slug}/desktop.png")
                .replace("/*DADOS*/null", json.dumps(D, ensure_ascii=False)))
    (pasta / "index.html").write_text(html, encoding="utf-8")
    prints(pasta)

    print(f"Prévia: previas/{slug}/  ->  https://juan-sued.github.io/previas/{slug}/")
    print(f"  domínio sugerido: {D['dominio']} ({'livre' if D['dominioLivre'] else 'CONFERIR, os candidatos estão registrados'})")
    print(f"  logo: {'sim' if tem_logo else 'não (usa as iniciais)'} · serviços: {'reais' if D['servicosReais'] else 'ilustrativos'} · avaliações reais: {len(D['reviews'])}")
    print(f"  horários: {'; '.join(x['dias'] + ' ' + x['texto'] for x in D['gruposHorario'])}")
    if a.publicar:
        subprocess.run(["git", "add", "-A", slug], cwd=PASTA, check=True)
        subprocess.run(["git", "commit", "-qm", f"Prévia {D['nomeCurto']}\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"], cwd=PASTA)
        subprocess.run(["git", "push", "-q"], cwd=PASTA, check=True)
        print("  publicada (o link fica no ar em 1 a 2 minutos)")


if __name__ == "__main__":
    main()
