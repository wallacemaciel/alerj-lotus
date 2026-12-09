# Projetos de lei da ALERJ (cópia automática do Lotus)

O Lotus da ALERJ (`alerjln1`) só abre em http e recusa acessos de fora do Brasil, mas a página oficial
`https://www3.alerj.rj.gov.br/lotus_notes/default.asp?id=161` mostra o mesmo conteúdo em https. Este repositório
tem um robô (GitHub Actions) que, todo dia às 6h e às 18h (horário de Brasília, dias úteis),
copia os projetos mais recentes da legislatura 2023-2027 (só a primeira página da lista e a ficha de cada projeto novo, respeitando os limites do servidor da ALERJ) e vai acumulando em JSON, acessível por https.

## Arquivos

| Arquivo | O que tem |
|---|---|
| `dados/projetos.json` | Todos os projetos já copiados (vai crescendo a cada execução) |
| `dados/projetos_2026.json` | Só os de 2026 |
| `diagnostico/ultima_execucao.json` | Como foi a última coleta (para conferir erros) |

Endereço direto (https), por exemplo:
`https://raw.githubusercontent.com/wallacemaciel/alerj-lotus/main/dados/projetos_2026.json`

## Notícias que podem virar lei (RJ)

Um segundo robô (`scripts/coletar_noticias.py`, workflow "Coletar notícias com potencial de virar lei") roda às 6h20, 12h20 e 18h20 (Brasília). Ele lê o Google Notícias (buscas sobre o Rio e o estado), G1 Rio, Agência Brasil, os assuntos em alta do Google Trends e os assuntos do momento no X (Twitter) no Rio de Janeiro (lidos em trends24.in, com getdaytrends.com de reserva, porque a API de tendências do X é paga; cada assunto do X ganha uma busca no Google Notícias para achar o fato por trás da hashtag), junta as matérias que falam do mesmo fato e faz uma triagem automática:

- **repercussão**: quantos veículos deram a notícia e se o assunto está em alta;
- **área e sinais de problema público** (denúncia, falta de, golpe, mortes, fiscalização…);
- **competência provável** pela CF/88 (concorrente, estadual, privativa da União) com o alerta de inconstitucionalidade mais comum;
- **projetos parecidos** entre os já copiados do Lotus da ALERJ;
- **nota de potencial** de 0 a 10 (alto ≥ 7, médio ≥ 5).

A triagem só escolhe o que vale ler. As sugestões de lei (ementa, espécie, iniciativa, fundamentação, checagem na ALERJ e nota da matriz) são escritas pela rodada diária do Painel Legislativo ALERJ a partir de `noticias_potencial.json`.

| Endereço (API, JSON por https) | O que tem |
|---|---|
| `https://raw.githubusercontent.com/wallacemaciel/alerj-lotus/main/dados/noticias_potencial.json` | Notícias do RJ com potencial alto ou médio, da maior nota para a menor |
| `https://raw.githubusercontent.com/wallacemaciel/alerj-lotus/main/dados/noticias.json` | Todas as notícias agrupadas dos últimos 7 dias |
| `https://raw.githubusercontent.com/wallacemaciel/alerj-lotus/main/dados/em_alta.json` | Assuntos em alta no Google Trends (Brasil) e no X (Rio de Janeiro), com o campo `origem` |
| `diagnostico/noticias_ultima_execucao.json` | Quantas notícias cada fonte devolveu e erros |

Campos de cada notícia: `titulo`, `link`, `veiculo`, `publicado_em`, `veiculos`, `n_veiculos`, `em_alta`, `rj`, `area`, `sinais_de_problema`, `competencia_provavel` (`tipo`, `fundamento`, `alerta`), `alerj_semelhantes`, `potencial`, `faixa`.

## Rodar agora

Aba **Actions** → "Coletar projetos do Lotus da ALERJ" (ou "Coletar notícias com potencial de virar lei") → **Run workflow**.

Fonte: Assembleia Legislativa do Estado do Rio de Janeiro. Dados públicos.
