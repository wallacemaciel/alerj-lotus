# Projetos de lei da ALERJ (cópia automática do Lotus)

O sistema Lotus da ALERJ (`alerjln1.alerj.rj.gov.br`) só abre em http. Este repositório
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

## Rodar agora

Aba **Actions** → "Coletar projetos do Lotus da ALERJ" → **Run workflow**.

Fonte: Assembleia Legislativa do Estado do Rio de Janeiro. Dados públicos.
