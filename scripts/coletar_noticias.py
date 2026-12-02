#!/usr/bin/env python3
"""Notícias do RJ e assuntos em alta com potencial de virar lei estadual.

Lê fontes abertas (RSS do Google Notícias, G1 Rio, Agência Brasil, O Dia e os
assuntos em alta do Google Trends), agrupa as matérias que tratam do mesmo
fato, mede a repercussão (quantos veículos deram e se o assunto está em alta)
e faz uma TRIAGEM automática do potencial legislativo: área temática, sinais
de problema público, competência provável (CF/88) e projetos parecidos já
copiados do Lotus da ALERJ (dados/projetos.json).

A triagem é mecânica (palavras-chave) e não substitui a análise jurídica: ela
só escolhe o que merece ser lido. As sugestões de lei são escritas depois, na
rodada diária do painel, a partir de dados/noticias_potencial.json.

Saída (todas em https via raw.githubusercontent.com):
  dados/noticias.json            todas as notícias agrupadas dos últimos 7 dias
  dados/noticias_potencial.json  só as de potencial alto ou médio, da maior nota para a menor
  dados/em_alta.json             assuntos em alta no Google Trends (Brasil)
  diagnostico/noticias_ultima_execucao.json
"""
import email.utils
import hashlib
import html
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

UA = "Mozilla/5.0 (compatible; alerj-noticias-coletor/1.0; consulta publica)"
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DADOS = os.path.join(RAIZ, "dados")
DIAG = os.path.join(RAIZ, "diagnostico")
ARQ = os.path.join(DADOS, "noticias.json")
ARQ_POT = os.path.join(DADOS, "noticias_potencial.json")
ARQ_ALTA = os.path.join(DADOS, "em_alta.json")
ARQ_PROJ = os.path.join(DADOS, "projetos.json")
JANELA_DIAS = 7
PAUSA = 1.5
log = []


def gnews(q):
    return ("https://news.google.com/rss/search?q=" + urllib.parse.quote(q)
            + "&hl=pt-BR&gl=BR&ceid=BR:pt-419")


# (nome, url, tipo, é do RJ por definição)
FONTES = [
    ("Google Notícias · Rio de Janeiro", gnews('"Rio de Janeiro" when:1d'), "noticias", False),
    ("Google Notícias · Estado do Rio", gnews('("estado do Rio" OR "governo do Rio" OR Alerj OR "Baixada Fluminense" OR Niterói OR "São Gonçalo" OR "Duque de Caxias" OR "Nova Iguaçu") when:2d'), "noticias", False),
    ("Google Notícias · problemas no RJ", gnews('"Rio de Janeiro" (denúncia OR golpe OR vítimas OR "falta de" OR abuso OR irregular OR fiscalização OR protesto) when:2d'), "noticias", False),
    ("Google Notícias · Alerj e leis", gnews('(Alerj OR "lei estadual" OR "projeto de lei") Rio when:3d'), "noticias", False),
    ("Google Notícias · Rio (seção)", "https://news.google.com/rss/headlines/section/geo/Rio%20de%20Janeiro?hl=pt-BR&gl=BR&ceid=BR:pt-419", "noticias", True),
    ("Google Notícias · Brasil (destaques)", "https://news.google.com/rss?hl=pt-BR&gl=BR&ceid=BR:pt-419", "noticias", False),
    ("G1 Rio", "https://g1.globo.com/dynamo/rj/rio-de-janeiro/rss2.xml", "noticias", True),
    ("Agência Brasil", "https://agenciabrasil.ebc.com.br/rss/ultimasnoticias/feed.xml", "noticias", False),
    ("Google Trends · em alta no Brasil", "https://trends.google.com/trending/rss?geo=BR", "tendencias", False),
    # Assuntos do momento no X (Twitter) no Rio. A API oficial de tendências do X é paga; estas
    # páginas públicas republicam a lista de "Assuntos do momento" por cidade. A segunda só é lida
    # se a primeira falhar.
    ("X (Twitter) · em alta no Rio", "https://trends24.in/brazil/rio-de-janeiro/", "x", False),
    ("X (Twitter) · em alta no Rio (getdaytrends)", "https://getdaytrends.com/brazil/rio-de-janeiro/", "x", False),
]
MAX_X_BUSCAS = 10  # assuntos do X que ganham uma busca no Google Notícias

# ---------------------------------------------------------------- texto

STOP = set("""a o e é de da do das dos em no na nos nas um uma uns umas para por pelo pela pelos pelas com sem
sob sobre que se ao aos à às ou mas como mais menos muito já não sim seu sua seus suas ele ela eles elas isso
isto esse essa este esta entre até após antes depois foi são ser ter tem têm há vai vão diz dizem após durante
contra rio janeiro rj g1 globo dia veja confira video vídeo ano anos hoje ontem amanhã nesta neste nessa
desse dessa novo nova novos novas pode podem após segundo""".split())


def sem_acento(t):
    return "".join(c for c in unicodedata.normalize("NFD", t) if unicodedata.category(c) != "Mn")


def norm(t):
    return re.sub(r"\s+", " ", sem_acento((t or "").lower())).strip()


def tokens(t):
    return {w for w in re.findall(r"[a-z0-9]{3,}", norm(t)) if w not in {sem_acento(s) for s in STOP}}


def limpar_html(t):
    t = re.sub(r"<[^>]+>", " ", html.unescape(t or ""))
    return re.sub(r"\s+", " ", html.unescape(t)).strip()


def contem(texto_norm, termos):
    achados = []
    for termo in termos:
        n = norm(termo)
        if re.search(r"(?<![a-z0-9])" + re.escape(n) + r"(?![a-z0-9])", texto_norm):
            achados.append(termo)
    return achados


# ------------------------------------------------- áreas e competência (CF/88)
# fundamento: dispositivos da CF/88 que costumam reger a matéria; alerta: o
# que normalmente impede ou limita a lei estadual de iniciativa parlamentar.
AREAS = {
    "Consumidor": {
        "termos": ["consumidor", "procon", "cobrança indevida", "cobrança abusiva", "preço abusivo", "golpe",
                   "fraude", "propaganda enganosa", "supermercado", "plano de saúde", "estacionamento",
                   "taxa extra", "cancelamento", "reclamações", "Reclame Aqui", "venda casada", "atendimento"],
        "tipo": "Concorrente", "fundamento": "CF art. 24, V e VIII (consumo e responsabilidade por dano ao consumidor)",
        "alerta": "Regras de contrato, crédito, seguros e telecomunicações são da União (CF art. 22, I, IV e VII). Mire em informação, atendimento e fiscalização pelo PROCON-RJ."},
    "Saúde": {
        "termos": ["hospital", "UPA", "SUS", "médico", "médicos", "vacina", "vacinação", "dengue", "chikungunya",
                   "saúde", "remédio", "medicamento", "maternidade", "fila de espera", "cirurgia", "leitos",
                   "ambulância", "Samu", "câncer", "autismo", "saúde mental", "clínica"],
        "tipo": "Concorrente e comum", "fundamento": "CF art. 24, XII (defesa da saúde) e art. 23, II",
        "alerta": "Criar atribuição ou estrutura na Secretaria de Saúde esbarra na iniciativa do Governador (CF art. 61, § 1º, II, por simetria); o Tema 917 do STF admite lei parlamentar que gere despesa sem mexer na estrutura dos órgãos."},
    "Educação": {
        "termos": ["escola", "escolas", "aluno", "alunos", "estudante", "professor", "professores", "ensino",
                   "creche", "Uerj", "Uenf", "Faetec", "merenda", "bullying", "Enem", "vestibular", "educação"],
        "tipo": "Concorrente", "fundamento": "CF art. 24, IX (educação e ensino)",
        "alerta": "Diretrizes e bases da educação são da União (CF art. 22, XXIV). Currículo e rotina das escolas da rede estadual dependem do Executivo."},
    "Segurança pública": {
        "termos": ["tiroteio", "bala perdida", "polícia", "policial", "PM", "Polícia Civil", "operação policial",
                   "milícia", "milicianos", "tráfico", "facção", "assalto", "roubo", "furto", "homicídio",
                   "latrocínio", "sequestro", "crime", "criminosos", "presídio", "Seap", "segurança pública",
                   "câmeras corporais", "arrastão"],
        "tipo": "Estadual (atuação) com limites", "fundamento": "CF art. 144, §§ 5º e 6º (polícias subordinadas ao Governador) e art. 24, XVI",
        "alerta": "Crimes e penas são da União (CF art. 22, I). Organização das polícias e da Seap é de iniciativa do Governador."},
    "Mulheres": {
        "termos": ["feminicídio", "violência doméstica", "violência contra a mulher", "Maria da Penha",
                   "assédio", "estupro", "importunação sexual", "medida protetiva", "misoginia"],
        "tipo": "Concorrente e comum", "fundamento": "CF art. 226, § 8º, art. 23 e art. 24, XII e XV",
        "alerta": "Tipos penais e processo são da União (CF art. 22, I). Cabem políticas de prevenção, acolhimento e informação."},
    "Criança e adolescente": {
        "termos": ["criança", "crianças", "adolescente", "adolescentes", "infantil", "bebê", "recém-nascido",
                   "Conselho Tutelar", "abuso infantil", "trabalho infantil", "adoção"],
        "tipo": "Concorrente", "fundamento": "CF art. 24, XV (proteção à infância e à juventude) e art. 227",
        "alerta": "Não pode alterar o ECA (lei federal); cabe suplementar com política estadual."},
    "Pessoa idosa": {
        "termos": ["idoso", "idosos", "idosa", "pessoa idosa", "aposentado", "aposentados", "asilo", "longa permanência"],
        "tipo": "Concorrente e comum", "fundamento": "CF art. 230 e art. 24, XII e XIV",
        "alerta": "Não pode contrariar o Estatuto da Pessoa Idosa (Lei federal 10.741/2003)."},
    "Pessoa com deficiência": {
        "termos": ["pessoa com deficiência", "deficiência", "PcD", "autista", "TEA", "cadeirante", "acessibilidade",
                   "Libras", "cego", "surdo", "síndrome de Down"],
        "tipo": "Concorrente", "fundamento": "CF art. 24, XIV (proteção e integração das pessoas com deficiência)",
        "alerta": "Observar a Lei Brasileira de Inclusão (Lei federal 13.146/2015)."},
    "Meio ambiente e animais": {
        "termos": ["meio ambiente", "poluição", "desmatamento", "lixo", "lixão", "Baía de Guanabara", "esgoto",
                   "queimada", "incêndio florestal", "maus-tratos", "animais", "cachorro", "cão", "gato",
                   "fauna", "lagoa", "praia", "praias", "Inea", "reciclagem", "plástico"],
        "tipo": "Concorrente", "fundamento": "CF art. 24, VI e VIII e art. 225",
        "alerta": "Licenciamento e fiscalização pelo Inea dependem do Executivo; normas gerais são federais."},
    "Defesa civil e chuvas": {
        "termos": ["chuva", "chuvas", "temporal", "enchente", "alagamento", "deslizamento", "desabamento",
                   "Defesa Civil", "área de risco", "calor extremo", "onda de calor", "ventania"],
        "tipo": "Comum", "fundamento": "CF art. 23, IX e XI e art. 144, § 5º (Corpo de Bombeiros)",
        "alerta": "Normas gerais de defesa civil são da União (CF art. 22, XXVIII); planos e obras dependem do Executivo."},
    "Transporte intermunicipal": {
        "termos": ["SuperVia", "trem", "trens", "metrô", "barcas", "CCR Barcas", "ônibus intermunicipal",
                   "intermunicipal", "Bilhete Único", "BRT", "VLT", "passagem", "tarifa", "Detro", "van"],
        "tipo": "Estadual (intermunicipal)", "fundamento": "CF art. 25, § 1º (competência remanescente) e Constituição do RJ",
        "alerta": "Transporte dentro de um só município é municipal (CF art. 30, V); regras de trânsito são da União (CF art. 22, XI). Concessões já contratadas exigem cuidado com o equilíbrio do contrato."},
    "Trânsito": {
        "termos": ["trânsito", "multa", "multas", "CNH", "Detran", "radar", "motorista", "motoristas",
                   "atropelamento", "acidente de trânsito", "motociclista", "patinete"],
        "tipo": "Privativa da União", "fundamento": "CF art. 22, XI (trânsito e transporte)",
        "alerta": "Lei estadual sobre regras de trânsito costuma ser declarada inconstitucional; prefira Indicação ou campanha educativa (CF art. 23, XII)."},
    "Serviços públicos (luz, água, gás)": {
        "termos": ["Light", "Enel", "falta de luz", "apagão", "energia elétrica", "conta de luz", "Cedae",
                   "Águas do Rio", "Iguá", "Rio+Saneamento", "falta d'água", "falta de água", "conta de água",
                   "Naturgy", "gás"],
        "tipo": "Misto", "fundamento": "Energia é da União (CF art. 22, IV); saneamento e gás canalizado têm titularidade estadual/municipal (CF art. 25, § 2º; art. 30, V)",
        "alerta": "O STF costuma derrubar lei estadual que interfere em contratos de concessão federal (energia). Para água e gás, avalie o contrato estadual e a Agenersa."},
    "Tributos e finanças": {
        "termos": ["ICMS", "IPVA", "ITCMD", "imposto", "impostos", "isenção", "benefício fiscal", "dívida",
                   "Regime de Recuperação Fiscal", "orçamento", "royalties", "arrecadação"],
        "tipo": "Estadual", "fundamento": "CF art. 155 e art. 24, I",
        "alerta": "Benefício de ICMS exige convênio no CONFAZ (CF art. 155, § 2º, XII, g); renúncia de receita exige estimativa de impacto (LRF art. 14; ADCT art. 113)."},
    "Tecnologia e dados": {
        "termos": ["inteligência artificial", "IA", "deepfake", "golpe digital", "golpe do Pix", "Pix",
                   "aplicativo", "aplicativos", "dados pessoais", "vazamento", "internet", "redes sociais",
                   "celular", "celulares", "bets", "apostas", "jogo do tigrinho"],
        "tipo": "Misto", "fundamento": "Proteção de dados e telecomunicações são da União (CF art. 22, IV e XXX)",
        "alerta": "Cabe ao Estado usar tecnologia nos próprios serviços, informar e proteger o consumidor; regular plataformas e apostas é da União."},
    "Emprego e renda": {
        "termos": ["emprego", "desemprego", "trabalhadores", "salário", "piso salarial", "ambulantes",
                   "entregadores", "motoristas de aplicativo", "empreendedor", "MEI", "pequenas empresas"],
        "tipo": "Misto", "fundamento": "Direito do trabalho é da União (CF art. 22, I); o piso regional estadual é autorizado pela LC federal 103/2000",
        "alerta": "Relação de emprego não pode ser regulada por lei estadual; cabem fomento, qualificação e crédito."},
    "Habitação e urbanismo": {
        "termos": ["moradia", "habitação", "despejo", "ocupação", "favela", "comunidade", "aluguel",
                   "Minha Casa Minha Vida", "regularização fundiária", "imóvel", "imóveis"],
        "tipo": "Comum e concorrente", "fundamento": "CF art. 23, IX e art. 24, I",
        "alerta": "Uso do solo urbano é municipal (CF art. 30, VIII); direito civil e locação são da União (CF art. 22, I)."},
    "Gestão pública e transparência": {
        "termos": ["licitação", "corrupção", "desvio", "superfaturamento", "contrato emergencial", "TCE",
                   "transparência", "servidores", "concurso", "servidor público", "Ministério Público"],
        "tipo": "Estadual (autonomia)", "fundamento": "CF art. 25 e art. 37",
        "alerta": "Regime e remuneração de servidores e estrutura de órgãos são de iniciativa do Governador (CF art. 61, § 1º, II, por simetria). Normas gerais de licitação são da União (CF art. 22, XXVII)."},
    "Cultura, esporte e turismo": {
        "termos": ["carnaval", "cultura", "museu", "teatro", "turismo", "turistas", "esporte", "Maracanã",
                   "torcida", "torcedores", "evento", "show", "réveillon"],
        "tipo": "Concorrente", "fundamento": "CF art. 24, VII e IX e art. 215 a 217",
        "alerta": "Datas comemorativas e títulos têm baixo impacto; prefira medidas de acesso, segurança e fomento."},
}

GATILHOS = ["denúncia", "denuncia", "denunciam", "denunciou", "denunciaram", "reclamam", "sofrem", "calor", "golpe", "vítima", "vítimas", "morte", "mortes", "morre", "morreu", "mortos",
            "falta de", "abuso", "abusivo", "abusiva", "irregular", "irregularidade", "sem fiscalização",
            "fiscalização", "proibir", "proíbe", "proibição", "regulamentar", "regulamentação", "lei", "projeto de lei",
            "obrigatório", "obrigatória", "obriga", "protesto", "revolta", "polêmica", "flagrante", "flagra",
            "descaso", "precário", "precária", "interditado", "interditada", "fechado", "fila", "espera",
            "aumento", "dispara", "recorde", "surto", "epidemia", "alerta", "risco", "perigo", "crise",
            "desrespeito", "discriminação", "racismo", "injúria", "violência", "agressão", "ataque",
            "prejuízo", "prejudicados", "reclamação", "reclamações", "Justiça manda", "MP pede", "investigação"]

RUIDO = ["BBB", "Big Brother", "novela", "horóscopo", "Mega-Sena", "Lotofácil", "Quina", "resultado do jogo",
         "escalação", "gol", "gols", "Brasileirão", "Libertadores", "Copa do Brasil", "Flamengo", "Fluminense",
         "Vasco", "Botafogo", "assistir ao vivo", "onde assistir", "celebridade", "famosos", "namoro",
         "reality", "A Fazenda", "previsão do tempo"]

MUNICIPIOS_RJ = ["Rio de Janeiro", "Niterói", "São Gonçalo", "Duque de Caxias", "Nova Iguaçu", "Belford Roxo",
                 "São João de Meriti", "Mesquita", "Nilópolis", "Queimados", "Japeri", "Seropédica", "Itaguaí",
                 "Magé", "Guapimirim", "Itaboraí", "Maricá", "Tanguá", "Rio Bonito", "Petrópolis", "Teresópolis",
                 "Nova Friburgo", "Campos dos Goytacazes", "Macaé", "Cabo Frio", "Búzios", "Arraial do Cabo",
                 "Araruama", "Saquarema", "Rio das Ostras", "Volta Redonda", "Barra Mansa", "Resende", "Angra dos Reis",
                 "Paraty", "Três Rios", "Vassouras", "Valença", "Itaperuna", "São Fidélis", "Paracambi",
                 "Barra do Piraí", "Mangaratiba", "Casimiro de Abreu", "Baixada Fluminense", "Região dos Lagos",
                 "Região Serrana", "Zona Norte", "Zona Oeste", "Zona Sul", "estado do Rio", "Alerj", "fluminense",
                 "Cláudio Castro", "governo do Rio", "Governo do Estado", "no Rio", "do Rio", "RJ", "carioca",
                 "cariocas", "Tijuca", "Copacabana", "Leblon", "Barra da Tijuca", "Complexo do Alemão", "Maré",
                 "Rocinha", "Centro do Rio", "Ponte Rio-Niterói", "MPRJ", "TJRJ", "TCE-RJ", "Cedae", "SuperVia"]

# expressões que contêm palavras-gatilho mas não são problema público
FALSOS = ["golpe de estado", "golpe de mestre", "trama golpista", "golpe de 2023", "8 de janeiro", "golpe de vista"]


# ---------------------------------------------------------------- rede

def baixar(url):
    time.sleep(PAUSA)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/rss+xml, application/xml, text/xml, */*"})
        with urllib.request.urlopen(req, timeout=40) as r:
            bruto = r.read()
            log.append({"url": url, "status": r.status, "bytes": len(bruto)})
            return bruto
    except urllib.error.HTTPError as e:
        log.append({"url": url, "status": e.code})
    except Exception as e:  # noqa: BLE001 - registra qualquer falha de rede
        log.append({"url": url, "status": None, "erro": repr(e)[:300]})
    return None


def data_iso(txt):
    if not txt:
        return None
    try:
        d = email.utils.parsedate_to_datetime(txt)
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return d.astimezone(timezone.utc).isoformat(timespec="seconds")
    except (TypeError, ValueError):
        pass
    try:
        return datetime.fromisoformat(txt.replace("Z", "+00:00")).astimezone(timezone.utc).isoformat(timespec="seconds")
    except ValueError:
        return None


def filho(el, nome):
    for c in el:
        if c.tag.split("}")[-1] == nome:
            return c
    return None


def ler_rss(bruto, nome_fonte, rj_fonte):
    try:
        raiz = ET.fromstring(bruto)
    except ET.ParseError as e:
        log.append({"fonte": nome_fonte, "erro_xml": str(e)[:200]})
        return []
    itens = []
    for it in raiz.iter():
        if it.tag.split("}")[-1] not in ("item", "entry"):
            continue
        g = lambda n: (filho(it, n).text if filho(it, n) is not None and filho(it, n).text else "")  # noqa: E731
        titulo = limpar_html(g("title"))
        link = g("link").strip()
        if not link and filho(it, "link") is not None:
            link = filho(it, "link").get("href", "")
        veiculo = limpar_html(g("source")) or nome_fonte
        if " - " in titulo and nome_fonte.startswith("Google Notícias"):
            corpo, _, fim = titulo.rpartition(" - ")
            if len(fim) <= 60:
                titulo, veiculo = corpo.strip(), (limpar_html(g("source")) or fim.strip())
        resumo = limpar_html(g("description") or g("summary"))
        if nome_fonte.startswith("Google Notícias"):
            resumo = ""  # a descrição do Google só repete o título e os links
        if titulo:
            itens.append({"titulo": titulo, "link": link, "veiculo": veiculo, "agregador": nome_fonte,
                          "publicado_em": data_iso(g("pubDate") or g("published") or g("updated")),
                          "resumo": resumo[:400], "rj_fonte": rj_fonte})
    return itens


def ler_trends(bruto):
    try:
        raiz = ET.fromstring(bruto)
    except ET.ParseError as e:
        log.append({"fonte": "trends", "erro_xml": str(e)[:200]})
        return []
    out = []
    for it in raiz.iter("item"):
        termo = (filho(it, "title").text or "").strip() if filho(it, "title") is not None else ""
        trafego = filho(it, "approx_traffic")
        noticias = []
        for c in it:
            if c.tag.split("}")[-1] == "news_item":
                t, u, s = filho(c, "news_item_title"), filho(c, "news_item_url"), filho(c, "news_item_source")
                noticias.append({"titulo": limpar_html(t.text if t is not None else ""),
                                 "link": (u.text or "").strip() if u is not None else "",
                                 "veiculo": limpar_html(s.text if s is not None else "")})
        if termo:
            out.append({"termo": termo, "origem": "Google Trends · Brasil",
                        "trafego": (trafego.text or "").strip() if trafego is not None else None,
                        "publicado_em": data_iso(filho(it, "pubDate").text if filho(it, "pubDate") is not None else None),
                        "noticias": noticias})
    return out


def termo_legivel(termo):
    """#SaudeNoRio -> Saude No Rio (para buscar e comparar)."""
    t = termo.lstrip("#")
    t = re.sub(r"(?<=[a-zà-ú])(?=[A-ZÀ-Ú])", " ", t)
    return re.sub(r"[_]+", " ", t).strip()


def ler_x(bruto, nome_fonte):
    """Lista de assuntos do momento no X, da hora mais recente."""
    t = bruto.decode("utf-8", "ignore")
    out, vistos = [], set()
    if "trends24" in nome_fonte or "trend-card" in t:
        # o site às vezes escreve os atributos sem aspas (class=trend-card__list)
        bloco = re.search(r'(?is)<ol[^>]*trend-card__list[^>]*>(.*?)</ol>', t)
        corpo = bloco.group(1) if bloco else ""
        for li in re.findall(r"(?is)<li[^>]*>(.*?)</li>", corpo):
            a = re.search(r"(?is)<a[^>]*>(.*?)</a>", li)
            if not a:
                continue
            termo = limpar_html(a.group(1))
            cont = re.search(r'data-count=["\']?(\d+)', li) or re.search(r'(?is)tweet-count[^>]*>([^<]+)<', li)
            if termo and termo.lower() not in vistos:
                vistos.add(termo.lower())
                out.append({"termo": termo, "trafego": cont.group(1).strip() if cont else None})
    if not out:  # getdaytrends e outros: links para /trend/
        for a in re.findall(r'(?is)<a[^>]*href="[^"]*/trend/[^"]*"[^>]*>(.*?)</a>', t):
            termo = limpar_html(a)
            if termo and termo.lower() not in vistos:
                vistos.add(termo.lower())
                out.append({"termo": termo, "trafego": None})
    return [{**x, "publicado_em": None, "noticias": [], "origem": "X (Twitter) · Rio"} for x in out[:30]]


# ------------------------------------------------------------ agrupamento

def agrupar(itens):
    grupos = []
    for it in itens:
        tk = tokens(it["titulo"])
        if not tk:
            continue
        melhor, sim = None, 0.0
        for g in grupos:
            inter = len(tk & g["tk"])
            j = inter / max(1, len(tk | g["tk"]))
            if (j >= 0.45 or (inter >= 4 and j >= 0.3)) and j > sim:
                melhor, sim = g, j
        if melhor:
            melhor["itens"].append(it)
            melhor["tk"] |= tk
        else:
            grupos.append({"tk": set(tk), "itens": [it]})
    return grupos


# ------------------------------------------------------------- ALERJ

def carregar_alerj():
    try:
        with open(ARQ_PROJ, encoding="utf-8") as f:
            projs = json.load(f).get("projetos") or []
    except (OSError, ValueError):
        return []
    out = []
    for p in projs:
        em = p.get("ementa") or ""
        if em:
            out.append({"numero": p.get("numero"), "ementa": em[:300], "autores": p.get("autores"),
                        "link": p.get("link"), "tk": tokens(em)})
    return out


def semelhantes_alerj(tk, alerj):
    achados = []
    for p in alerj:
        inter = tk & p["tk"]
        if len(inter) >= 3:
            j = len(inter) / max(1, min(len(tk), len(p["tk"])))
            if j >= 0.25:
                achados.append((j, p, sorted(inter)))
    achados.sort(key=lambda x: -x[0])
    return [{"numero": p["numero"], "ementa": p["ementa"], "autores": p["autores"], "link": p["link"],
             "palavras_em_comum": inter[:8], "similaridade": "Temática (triagem automática; confirmar)"}
            for j, p, inter in achados[:3]]


# ------------------------------------------------------------- triagem

def avaliar(grupo, trends, alerj):
    itens = sorted(grupo["itens"], key=lambda i: (not i["rj_fonte"], -(len(i["resumo"]))))
    principal = itens[0]
    texto = norm(" ".join(i["titulo"] + " " + i["resumo"] for i in itens))
    for f in FALSOS:
        texto = texto.replace(norm(f), " ")
    veiculos = sorted({i["veiculo"] for i in itens if i["veiculo"]})
    rj_termos = contem(texto, MUNICIPIOS_RJ)
    rj = bool(rj_termos) or any(i["rj_fonte"] for i in itens)

    areas = []
    for nome, a in AREAS.items():
        hits = contem(texto, a["termos"])
        if hits:
            areas.append((len(hits), nome, hits))
    areas.sort(key=lambda x: -x[0])
    gat = contem(texto, GATILHOS)
    ruido = contem(texto, RUIDO)

    em_alta = []
    for t in trends:
        tt = tokens(termo_legivel(t["termo"]))
        if str(t.get("origem", "")).startswith("X"):
            # assunto do X: vale se a notícia veio da busca daquele assunto ou cita o termo inteiro
            if any(i["agregador"] == "X em alta: " + t["termo"] for i in itens) or (len(tt) >= 2 and tt <= grupo["tk"]):
                em_alta.append({"termo": t["termo"], "trafego": t["trafego"], "origem": t.get("origem")})
            continue
        nt = set().union(*(tokens(n["titulo"]) for n in t["noticias"])) if t["noticias"] else set()
        # termo de uma palavra só ("beijo", "tribunal") casa com muita coisa: exige as notícias do termo
        if (len(tt) >= 2 and tt <= grupo["tk"]) or (nt and len(nt & grupo["tk"]) >= 4):
            em_alta.append({"termo": t["termo"], "trafego": t["trafego"], "origem": t.get("origem")})

    nota = 0.0
    if areas:
        nota += 2.5 + min(areas[0][0], 3) * 0.5
    nota += min(len(gat), 4) * 0.75
    nota += min(len(veiculos) - 1, 4) * 0.6
    nota += 1.5 if em_alta else 0
    nota += 1.0 if rj else -2.0
    comp = None
    if areas:
        a = AREAS[areas[0][1]]
        comp = {"tipo": a["tipo"], "fundamento": a["fundamento"], "alerta": a["alerta"]}
        if a["tipo"].startswith("Privativa"):
            nota -= 2.0
    if ruido and not gat:
        nota -= 3.0
    nota = round(max(0.0, min(10.0, nota)), 1)
    faixa = "alto" if nota >= 7 else "médio" if nota >= 5 else "baixo"

    pubs = [i["publicado_em"] for i in itens if i["publicado_em"]]
    chave = principal["link"] or principal["titulo"]
    return {
        "id": hashlib.sha1(norm(principal["titulo"]).encode()).hexdigest()[:12],
        "titulo": principal["titulo"],
        "link": principal["link"],
        "veiculo": principal["veiculo"],
        "resumo": next((i["resumo"] for i in itens if i["resumo"]), ""),
        "publicado_em": max(pubs) if pubs else None,
        "veiculos": veiculos,
        "n_veiculos": len(veiculos),
        "outras_materias": [{"titulo": i["titulo"], "link": i["link"], "veiculo": i["veiculo"]}
                            for i in itens[1:6] if i["link"] != chave],
        "em_alta": em_alta,
        "rj": rj,
        "referencias_rj": rj_termos[:6],
        "area": areas[0][1] if areas else None,
        "outras_areas": [a[1] for a in areas[1:3]],
        "palavras_da_area": areas[0][2][:6] if areas else [],
        "sinais_de_problema": gat[:8],
        "competencia_provavel": comp,
        "alerj_semelhantes": semelhantes_alerj(grupo["tk"], alerj) if areas else [],
        "potencial": nota,
        "faixa": faixa,
        "metodo": "Triagem automática por palavras-chave; não substitui a análise da matriz da seção 8.",
    }


# ------------------------------------------------------------- arquivos

def carregar(caminho, padrao):
    try:
        with open(caminho, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return padrao


def salvar_texto(caminho, texto):
    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    with open(caminho, "w", encoding="utf-8") as f:
        f.write(texto)


def salvar(caminho, obj):
    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    with open(caminho, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def main():
    agora_dt = datetime.now(timezone.utc)
    agora = agora_dt.isoformat(timespec="seconds")
    corte = (agora_dt - timedelta(days=JANELA_DIAS)).isoformat(timespec="seconds")

    itens, trends, x_rio, por_fonte = [], [], [], {}
    for nome, url, tipo, rj in FONTES:
        if tipo == "x" and x_rio:
            continue  # já leu os assuntos do X na fonte anterior
        bruto = baixar(url)
        if not bruto:
            por_fonte[nome] = 0
            continue
        if tipo == "tendencias":
            trends = ler_trends(bruto)
            por_fonte[nome] = len(trends)
        elif tipo == "x":
            x_rio = ler_x(bruto, nome)
            por_fonte[nome] = len(x_rio)
            if not x_rio:  # guarda um trecho da página para ajustar o leitor se o site mudar
                txt = bruto.decode("utf-8", "ignore")
                k = max(0, txt.find("<ol"))
                salvar_texto(os.path.join(DIAG, "x_pagina_nao_lida.html"), txt[k:k + 6000])
        else:
            lidos = [i for i in ler_rss(bruto, nome, rj) if not i["publicado_em"] or i["publicado_em"] >= corte]
            por_fonte[nome] = len(lidos)
            itens.extend(lidos)

    # as notícias por trás dos assuntos em alta também entram no agrupamento
    for t in trends:
        for n in t["noticias"]:
            if n["titulo"]:
                itens.append({"titulo": n["titulo"], "link": n["link"], "veiculo": n["veiculo"],
                              "agregador": "Google Trends", "publicado_em": t["publicado_em"],
                              "resumo": "", "rj_fonte": False})

    # cada assunto do X ganha uma busca no Google Notícias, para achar o fato por trás da hashtag
    for t in [x for x in x_rio if not contem(norm(termo_legivel(x["termo"])), RUIDO)][:MAX_X_BUSCAS]:
        bruto = baixar(gnews('"' + termo_legivel(t["termo"]) + '" when:1d'))
        lidos = ler_rss(bruto, "Google Notícias · assunto do X", False)[:8] if bruto else []
        t["noticias"] = [{"titulo": i["titulo"], "link": i["link"], "veiculo": i["veiculo"]} for i in lidos]
        for i in lidos:
            i["agregador"] = "X em alta: " + t["termo"]
        itens.extend(lidos)
    trends = trends + x_rio

    alerj = carregar_alerj()
    novas = [avaliar(g, trends, alerj) for g in agrupar(itens)]

    banco = carregar(ARQ, {"noticias": []})
    por_id = {n["id"]: n for n in banco.get("noticias") or [] if (n.get("visto_em") or "") >= corte}
    for n in novas:
        antiga = por_id.get(n["id"])
        n["primeira_vez_em"] = antiga.get("primeira_vez_em", agora) if antiga else agora
        n["visto_em"] = agora
        if antiga:  # guarda a maior repercussão já vista
            n["n_veiculos"] = max(n["n_veiculos"], antiga.get("n_veiculos", 0))
            n["potencial"] = max(n["potencial"], antiga.get("potencial", 0))
            n["faixa"] = "alto" if n["potencial"] >= 7 else "médio" if n["potencial"] >= 5 else "baixo"
        por_id[n["id"]] = n

    todas = sorted(por_id.values(), key=lambda n: (n["potencial"], n.get("publicado_em") or ""), reverse=True)
    potencial = [n for n in todas if n["faixa"] in ("alto", "médio") and n["rj"]]

    sobre = {"atualizado_em": agora, "janela_dias": JANELA_DIAS,
             "fontes": [{"nome": n, "url": u, "itens_lidos": por_fonte.get(n, 0)} for n, u, _, _ in FONTES],
             "aviso": "Triagem automática. Competência e semelhança na ALERJ são indicações preliminares; confirme antes de protocolar."}
    salvar(ARQ, {**sobre, "total": len(todas), "noticias": todas})
    salvar(ARQ_POT, {**sobre, "total": len(potencial), "noticias": potencial})
    salvar(ARQ_ALTA, {"atualizado_em": agora, "fonte": "Google Trends (Brasil) e assuntos do momento no X (Rio de Janeiro)",
                      "total": len(trends), "assuntos": trends})
    resumo = {"executado_em": agora, "itens_lidos": len(itens), "grupos_novos": len(novas),
              "acumulado_7_dias": len(todas), "potencial_alto_ou_medio": len(potencial),
              "em_alta": len(trends), "em_alta_x_rio": len(x_rio), "por_fonte": por_fonte, "requisicoes": log}
    salvar(os.path.join(DIAG, "noticias_ultima_execucao.json"), resumo)
    print(json.dumps({k: v for k, v in resumo.items() if k != "requisicoes"}, ensure_ascii=False))
    if not itens:
        print("Nenhuma fonte de notícias respondeu.", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
