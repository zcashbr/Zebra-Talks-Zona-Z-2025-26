#!/usr/bin/env python3
"""Atualiza as listas automáticas de Zona Z (Substack) e de vídeos/lives (YouTube).

Gera:
  zona-z/lista-automatica.md        todos os textos do Substack, separados por ano
  zebra-talk/lista-automatica.md    todos os vídeos e transmissões do canal, separados por ano

Os arquivos README.md de cada pasta (curados à mão) não são alterados.
"""
import json
import subprocess
import sys
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

SUBSTACK = "https://zcashbrazil.substack.com"
CANAL = "https://www.youtube.com/@zcashbrasil"
RAIZ = Path(__file__).resolve().parent.parent


CABECALHOS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "application/json, text/xml, */*",
}


def baixar(url):
    req = urllib.request.Request(url, headers=CABECALHOS)
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8")


def posts_via_api():
    posts, offset = [], 0
    while True:
        lote = json.loads(baixar(f"{SUBSTACK}/api/v1/archive?sort=new&limit=50&offset={offset}"))
        if not lote:
            break
        posts.extend(lote)
        offset += len(lote)
    return posts


def posts_via_sitemap_e_feed():
    """Plano B: sitemap (todos os endereços e datas) + feed RSS (títulos dos mais recentes)."""
    import re
    import xml.etree.ElementTree as ET

    ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    raiz = ET.fromstring(baixar(f"{SUBSTACK}/sitemap.xml"))
    titulos = {}
    try:
        feed = ET.fromstring(baixar(f"{SUBSTACK}/feed"))
        for item in feed.iter("item"):
            titulos[(item.findtext("link") or "").split("?")[0]] = item.findtext("title")
    except Exception as e:
        print("Feed RSS indisponível:", e, file=sys.stderr)
    posts = []
    for u in raiz.findall("s:url", ns):
        loc = u.findtext("s:loc", namespaces=ns) or ""
        m = re.search(r"/p/([^/?#]+)$", loc)
        if not m:
            continue
        data = u.findtext("s:lastmod", namespaces=ns) or "1970-01-01T00:00:00Z"
        titulo = titulos.get(loc) or m.group(1).replace("-", " ").capitalize() + " (título pelo endereço)"
        posts.append({"type": "newsletter", "post_date": data, "title": titulo, "canonical_url": loc})
    return posts


def posts_substack():
    try:
        posts = posts_via_api()
        if posts:
            return posts
        print("API do Substack devolveu lista vazia; usando sitemap.", file=sys.stderr)
    except Exception as e:
        print("API do Substack falhou:", e, "; usando sitemap.", file=sys.stderr)
    return posts_via_sitemap_e_feed()


def videos_youtube():
    vistos, itens = set(), []
    for aba in ("streams", "videos"):
        saida = subprocess.run(
            ["yt-dlp", "--flat-playlist", "--dump-json", "--no-warnings", f"{CANAL}/{aba}"],
            capture_output=True, text=True,
        )
        for linha in saida.stdout.splitlines():
            try:
                v = json.loads(linha)
            except json.JSONDecodeError:
                continue
            if v.get("id") and v["id"] not in vistos:
                vistos.add(v["id"])
                itens.append(v)
    completar_datas(itens)
    return itens


def completar_datas(itens):
    """A lista rápida não traz datas; busca a data de publicação de cada vídeo."""
    urls = [f"https://www.youtube.com/watch?v={v['id']}" for v in itens]
    por_id = {v["id"]: v for v in itens}
    for i in range(0, len(urls), 40):
        saida = subprocess.run(
            ["yt-dlp", "--skip-download", "--ignore-errors", "--no-warnings",
             "--print", "%(id)s\t%(upload_date)s\t%(release_date)s"] + urls[i:i + 40],
            capture_output=True, text=True,
        )
        for linha in saida.stdout.splitlines():
            partes = linha.split("\t")
            if len(partes) == 3 and partes[0] in por_id:
                data = partes[2] if partes[2] not in ("NA", "") else partes[1]
                if data not in ("NA", ""):
                    por_id[partes[0]]["upload_date"] = data


def data_iso(texto):
    return datetime.fromisoformat(texto.replace("Z", "+00:00")).astimezone(timezone.utc)


def celula(texto):
    return (texto or "").replace("|", "/").replace("\n", " ").strip()


def tabela_por_ano(linhas, cabecalho):
    por_ano = defaultdict(list)
    for dt, cols in linhas:
        por_ano[dt.year].append((dt, cols))
    partes = []
    for ano in sorted(por_ano, reverse=True):
        partes.append(f"## {ano}\n")
        partes.append("| " + " | ".join(cabecalho) + " |")
        partes.append("|" + "|".join("---" for _ in cabecalho) + "|")
        for _, cols in sorted(por_ano[ano], key=lambda x: x[0]):
            partes.append("| " + " | ".join(cols) + " |")
        partes.append("")
    return "\n".join(partes)


def escrever_zona_z(posts):
    linhas = []
    for p in posts:
        if p.get("type") not in (None, "newsletter", "podcast", "thread"):
            continue
        dt = data_iso(p["post_date"])
        titulo = celula(p.get("title"))
        url = p.get("canonical_url") or f"{SUBSTACK}/p/{p.get('slug')}"
        linhas.append((dt, [dt.strftime("%d/%m/%Y"), titulo, f"[ler]({url})"]))
    texto = (
        "# Zona Z (lista automática)\n\n"
        f"Gerada a partir de {SUBSTACK}. Não edite à mão: o arquivo é refeito toda semana.\n\n"
        + tabela_por_ano(linhas, ["Data", "Título", "Link"])
    )
    (RAIZ / "zona-z" / "lista-automatica.md").write_text(texto, encoding="utf-8")
    return len(linhas)


def escrever_youtube(videos):
    linhas = []
    for v in videos:
        ts = v.get("timestamp") or v.get("release_timestamp")
        if ts:
            dt = datetime.fromtimestamp(ts, tz=timezone.utc)
            data = dt.strftime("%d/%m/%Y")
        elif v.get("upload_date"):
            dt = datetime.strptime(v["upload_date"], "%Y%m%d").replace(tzinfo=timezone.utc)
            data = dt.strftime("%d/%m/%Y")
        else:
            dt, data = datetime(1970, 1, 1, tzinfo=timezone.utc), "sem data"
        url = f"https://www.youtube.com/watch?v={v['id']}"
        linhas.append((dt, [data, celula(v.get("title")), f"[YouTube]({url})"]))
    texto = (
        "# Vídeos e lives do canal (lista automática)\n\n"
        f"Gerada a partir de {CANAL}. Inclui todas as transmissões e vídeos, não só os Zebra Talks. "
        "Vídeos sem data aparecem em 1970. Não edite à mão: o arquivo é refeito toda semana.\n\n"
        + tabela_por_ano(linhas, ["Data", "Título", "Link"])
    )
    (RAIZ / "zebra-talk" / "lista-automatica.md").write_text(texto, encoding="utf-8")
    return len(linhas)


def main():
    (RAIZ / "zona-z").mkdir(exist_ok=True)
    (RAIZ / "zebra-talk").mkdir(exist_ok=True)
    erros = 0
    try:
        print("Zona Z:", escrever_zona_z(posts_substack()), "textos")
    except Exception as e:  # mantém o resto da rotina funcionando
        print("Falha no Substack:", repr(e), file=sys.stderr)
        erros += 1
    try:
        n = escrever_youtube(videos_youtube())
        print("YouTube:", n, "vídeos")
        if n == 0:
            erros += 1
    except Exception as e:
        print("Falha no YouTube:", repr(e), file=sys.stderr)
        erros += 1
    return 1 if erros == 2 else 0


if __name__ == "__main__":
    sys.exit(main())
