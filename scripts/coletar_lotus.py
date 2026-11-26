#!/usr/bin/env python3
"""Copia os projetos de lei mais recentes da ALERJ e vai acumulando em JSON.

Fonte: página oficial em https www3.alerj.rj.gov.br/lotus_notes/default.asp?id=161
("Projetos 2023-2027"), que mostra o conteúdo do Lotus. Respeita os limites do
servidor: abre só a primeira página da lista (15 mais recentes) e a ficha de
cada projeto ainda não guardado, com pausa entre pedidos.
"""
import base64
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

PORTAL = "https://www3.alerj.rj.gov.br/lotus_notes/default.asp"
ID_LEGISLATURA = os.environ.get("ALERJ_ID", "161")  # 161 = Projetos 2023-2027
PAUSA = 3
MAX_FICHAS = 20
UA = "Mozilla/5.0 (compatible; alerj-lotus-coletor/2.0; consulta publica)"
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
            log.append({"url": url, "status": r.status, "bytes": len(bruto)})
            for cs in ("utf-8", "latin-1"):
                try:
                    return bruto.decode(cs)
                except UnicodeDecodeError:
                    pass
    except urllib.error.HTTPError as e:
        log.append({"url": url, "status": e.code})
    except Exception as e:
        log.append({"url": url, "status": None, "erro": repr(e)})
    return None


def limpar(fragmento):
    t = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", fragmento)
    t = re.sub(r"(?i)<br\s*/?>|</(p|tr|div|li|h\d)>", "\n", t)
    t = re.sub(r"<[^>]+>", " ", t)
    t = html.unescape(t)
    linhas = [re.sub(r"[ \t\xa0]+", " ", l).strip() for l in t.splitlines()]
    return "\n".join(l for l in linhas if l)


def numero_de(codigo):
    # 20260308570 -> 8570/2026
    if codigo and len(codigo) == 11 and codigo.isdigit():
        return f"{int(codigo[6:])}/{codigo[:4]}"
    return None


def ler_lista(pagina):
    itens = []
    for tr in re.findall(r"(?is)<tr>(.*?)</tr>", pagina):
        m = re.search(r'data-role="([^"]*OpenDocument)"[^>]*>\s*(\d{6,})\s*<', tr)
        if not m:
            continue
        caminho, codigo = html.unescape(m.group(1)), m.group(2)
        tds = [limpar(td) for td in re.findall(r"(?is)<td[^>]*>(.*?)</td>", tr)]
        ementa_bruta = tds[2] if len(tds) > 2 else ""
        ementa = ementa_bruta.split("=>")[0].strip()
        com = re.search(r"\{([^}]*)\}", ementa_bruta)
        itens.append({
            "codigo": codigo,
            "numero": numero_de(codigo),
            "ementa": ementa,
            "comissoes_resumo": com.group(1).strip() if com else None,
            "data_publicacao": tds[3] if len(tds) > 3 else None,
            "autores": tds[4] if len(tds) > 4 else None,
            "caminho_lotus": caminho,
            "link": f"{PORTAL}?id={ID_LEGISLATURA}&url="
                    + base64.b64encode(caminho.encode()).decode(),
        })
    return itens


def campo(txt, rotulo, ate):
    m = re.search(rf"{rotulo}\s+(.*?)\s+(?:{ate})", txt, re.S)
    v = m.group(1).strip() if m else None
    return v or None


def ler_ficha(item):
    pag = baixar(item["link"])
    if not pag:
        return
    txt = limpar(pag)
    m = re.search(r"\n(PROJETO DE LEI N|PROJETO DE RESOLU|PROJETO DE LEI COMPLEMENTAR|INDICAÇÃO|PROPOSTA DE EMENDA)", txt)
    if m:
        txt = txt[m.start() + 1:]
    fim = txt.find("Clique aqui caso você tenha dificuldade")
    txt = txt[:fim] if fim > 0 else txt
    ib = txt.find("Informações Básicas")
    item["texto_integral"] = txt[:ib].strip()[:30000] if ib > 0 else None
    info = txt[ib:] if ib > 0 else txt
    item["protocolo"] = campo(info, "Protocolo", "Mensagem|Regime")
    item["regime"] = campo(info, "Regime de Tramitação", "Link:|Datas:")
    item["data_entrada"] = campo(info, "Entrada", "Despacho")
    item["data_despacho"] = campo(info, "Despacho", "Publicação")
    item["comissoes"] = re.findall(r"\d{2}\.:\s*([^\n]+)", info) or None
    m = re.search(r"TRAMITAÇÃO DO (.+?)\n(.*)", info, re.S)
    item["titulo"] = m.group(1).strip() if m else None
    item["tramitacao"] = m.group(2).strip()[:8000] if m else None


def carregar():
    try:
        with open(ARQ, encoding="utf-8") as f:
            d = json.load(f)
            return d if d.get("projetos") is not None else {"projetos": []}
    except (OSError, ValueError):
        return {"projetos": []}


def salvar(caminho, obj):
    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    with open(caminho, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def main():
    agora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    banco = carregar()
    por_codigo = {p.get("codigo"): p for p in banco["projetos"] if p.get("codigo")}
    pag = baixar(f"{PORTAL}?id={ID_LEGISLATURA}")
    lista = ler_lista(pag) if pag else []
    novos = 0
    for item in lista:
        antigo = por_codigo.get(item["codigo"])
        if antigo:
            antigo["visto_em"] = agora
            continue
        if novos >= MAX_FICHAS:
            break
        ler_ficha(item)
        item["coletado_em"] = item["visto_em"] = agora
        por_codigo[item["codigo"]] = item
        novos += 1
    projetos = sorted(por_codigo.values(), key=lambda p: p.get("codigo") or "", reverse=True)
    salvar(ARQ, {"atualizado_em": agora, "fonte": f"{PORTAL}?id={ID_LEGISLATURA}",
                 "total": len(projetos), "projetos": projetos})
    de2026 = [p for p in projetos if (p.get("codigo") or "").startswith("2026")]
    salvar(ARQ_2026, {"atualizado_em": agora, "total": len(de2026), "projetos": de2026})
    resumo = {"executado_em": agora, "na_lista": len(lista), "novos": novos,
              "total_acumulado": len(projetos), "requisicoes": log}
    salvar(os.path.join(DIAG, "ultima_execucao.json"), resumo)
    print(json.dumps({k: v for k, v in resumo.items() if k != "requisicoes"}, ensure_ascii=False))
    if not lista:
        print("Não foi possível ler a lista da ALERJ.", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
