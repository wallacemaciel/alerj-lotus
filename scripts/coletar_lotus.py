#!/usr/bin/env python3
"""Copia os projetos mais recentes do Lotus da ALERJ e vai acumulando em JSON.

Respeita os limites do servidor da ALERJ: abre só a primeira página da lista
(os ~15 mais recentes) e a ficha de cada projeto ainda não guardado.
Não usa paginação, listas grandes nem a saída JSON do Domino.
Roda no GitHub Actions, porque o Lotus só responde em http.
"""
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

# Página "Projetos 2023-2027" do portal da ALERJ, que leva à lista do Lotus.
INICIO = os.environ.get(
    "LOTUS_LISTA", "http://www3.alerj.rj.gov.br/lotus_notes/default.asp?id=161"
)
PAUSA = 3            # segundos entre pedidos, para não pesar no servidor
MAX_FICHAS = 20      # fichas novas por execução
UA = "Mozilla/5.0 (compatible; alerj-lotus-coletor/1.0; consulta publica diaria)"
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ARQ = os.path.join(RAIZ, "dados", "projetos.json")
ARQ_2026 = os.path.join(RAIZ, "dados", "projetos_2026.json")
DIAG = os.path.join(RAIZ, "diagnostico")
log = []


def baixar(url):
    time.sleep(PAUSA)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=60) as r:
            bruto = r.read()
            m = re.search(r"charset=([\w-]+)", r.headers.get("Content-Type", ""))
            cs = m.group(1) if m else "latin-1"
            try:
                texto = bruto.decode(cs)
            except (LookupError, UnicodeDecodeError):
                texto = bruto.decode("latin-1")
            log.append({"url": url, "final": r.geturl(), "status": r.status, "bytes": len(bruto)})
            return r.geturl(), texto
    except urllib.error.HTTPError as e:
        log.append({"url": url, "status": e.code, "erro": e.read()[:500].decode("latin-1", "replace")})
    except Exception as e:
        log.append({"url": url, "status": None, "erro": repr(e)})
    return url, None


def links(base, pagina):
    for m in re.finditer(r'(?:href|src)\s*=\s*["\']?([^"\'\s>]+)', pagina, re.I):
        yield urllib.parse.urljoin(base, html.unescape(m.group(1)))


def texto_limpo(pagina):
    p = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", pagina)
    p = re.sub(r"(?i)<br\s*/?>|</(p|tr|div|li|h\d)>", "\n", p)
    p = re.sub(r"(?i)</t[dh]>", " \t ", p)
    p = re.sub(r"<[^>]+>", " ", p)
    p = html.unescape(p)
    linhas = [re.sub(r"[ \t\xa0]+", " ", l).strip() for l in p.splitlines()]
    return "\n".join(l for l in linhas if l)


def achar_lista():
    """Segue redirecionamentos e frames até a página com links OpenDocument."""
    fila, vistos = [INICIO], set()
    while fila and len(vistos) < 6:
        url = fila.pop(0)
        if url in vistos:
            continue
        vistos.add(url)
        final, pag = baixar(url)
        if not pag:
            continue
        docs = [l for l in links(final, pag) if "opendocument" in l.lower()]
        if docs:
            return final, pag, list(dict.fromkeys(docs))
        # meta refresh, frames e redirecionamentos por javascript
        for l in links(final, pag):
            if ".nsf" in l.lower() and l not in vistos and not re.search(r"\.(gif|jpe?g|png|css|js)$", l, re.I):
                fila.append(l)
        for m in re.finditer(r"(?:location(?:\.href)?|url)\s*=\s*['\"]?([^'\";>\s]+)", pag, re.I):
            fila.append(urllib.parse.urljoin(final, m.group(1)))
    return None, None, []


ROTULOS = {
    "numero": r"(?:projeto de lei|proposi[cç][aã]o)\s*(?:n[ºo°.]*)?\s*([\d.]+\s*/\s*\d{2,4})",
    "autor": r"autor(?:es|\(es\))?\s*[:\-]?\s*\n?\s*([^\n]{3,300})",
    "ementa": r"ementa\s*[:\-]?\s*\n?\s*([^\n]{10,2000})",
    "data": r"(?:data de publica[cç][aã]o|publica[cç][aã]o|data)\s*[:\-]?\s*(\d{2}/\d{2}/\d{4})",
}


def ler_ficha(url):
    final, pag = baixar(url)
    if not pag:
        return None
    txt = texto_limpo(pag)
    reg = {"link": final, "unid": (re.search(r"/([0-9a-f]{32})\?", final, re.I) or [None, None])[1]}
    for campo, rx in ROTULOS.items():
        m = re.search(rx, txt, re.I)
        reg[campo] = m.group(1).strip() if m else None
    if not reg["numero"]:
        m = re.search(r"\b(\d{1,2}\.?\d{3}|\d{1,4})\s*/\s*(20\d{2})\b", txt)
        reg["numero"] = f"{m.group(1)}/{m.group(2)}" if m else None
    reg["texto"] = txt[:20000]
    return reg


def carregar():
    try:
        with open(ARQ, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"projetos": []}


def salvar(caminho, obj):
    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    with open(caminho, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def main():
    agora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    banco = carregar()
    conhecidos = {p.get("unid") or p.get("link") for p in banco["projetos"]}
    url_lista, pag_lista, docs = achar_lista()
    if pag_lista:
        os.makedirs(DIAG, exist_ok=True)
        with open(os.path.join(DIAG, "lista.html"), "w", encoding="utf-8") as f:
            f.write(pag_lista)
    novos = []
    for d in docs:
        unid = (re.search(r"/([0-9a-f]{32})\?", d, re.I) or [None, None])[1]
        if (unid or d) in conhecidos:
            continue
        if len(novos) >= MAX_FICHAS:
            break
        reg = ler_ficha(d)
        if reg:
            reg["coletado_em"] = agora
            novos.append(reg)
            conhecidos.add(reg["unid"] or reg["link"])
    banco["projetos"] = novos + banco["projetos"]
    banco.update(atualizado_em=agora, fonte=url_lista or INICIO, total=len(banco["projetos"]))
    salvar(ARQ, banco)
    de2026 = [p for p in banco["projetos"] if re.search(r"/(20)?26\b", p.get("numero") or "")
              or (p.get("data") or "").endswith("2026")]
    salvar(ARQ_2026, {"atualizado_em": agora, "total": len(de2026), "projetos": de2026})
    resumo = {"executado_em": agora, "lista": url_lista, "links_na_lista": len(docs),
              "novos": len(novos), "total_acumulado": len(banco["projetos"]), "requisicoes": log}
    salvar(os.path.join(DIAG, "ultima_execucao.json"), resumo)
    print(json.dumps({k: v for k, v in resumo.items() if k != "requisicoes"}, ensure_ascii=False))
    if not docs:
        print("Não foi possível ler a lista do Lotus. Veja diagnostico/ultima_execucao.json", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
