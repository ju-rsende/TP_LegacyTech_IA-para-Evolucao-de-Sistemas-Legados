# StaleGuard — auditoria de código temporário vencido com apoio de IA

Prova de conceito do Trabalho Integrador **LegacyTech: IA para Evolução de Sistemas Legados**
(Tópicos em Engenharia de Software — PUC Minas). Autora: Julia Gabriela de Resende.

## O problema

Todo sistema legado acumula código que nasceu para ser **provisório**: workarounds para bugs de
terceiros, camadas de compatibilidade, migrações de dados, flags experimentais, testes desativados.
Quase sempre há um comentário dizendo quando ele deveria sair:

```python
# TODO(temp): remove legacy payment fallback after 2025-06-30
# Remove when we drop Python 3.8 support
# Workaround for microsoft/vscode#189076 — remove when it is fixed
# Gambiarra provisória até o fim do primeiro trimestre de 2027, quando entra o novo ERP
```

O problema é que **ninguém volta para conferir**. A condição é satisfeita (a data passa, a issue é
fechada, a versão é lançada) e o código fica. É dívida técnica **autoadmitida** (SATD) que
deixou de ser uma decisão consciente e virou dívida esquecida: aumenta o código a manter, confunde
quem chega (dívida de conhecimento) e esconde caminhos mortos. Times grandes fazem essa auditoria à
mão — por exemplo, a issue [microsoft/vscode#326491](https://github.com/microsoft/vscode/issues/326491)
lista dezenas de itens verificados um a um.

## A ferramenta

O StaleGuard automatiza essa auditoria em quatro etapas. A IA participa de **uma** delas:

```
 projeto legado (git)
        │
 [1] Scanner ───────── encontra comentários suspeitos + contexto + autoria e data (git blame)
        │                                                         (determinístico, alta revocação)
 [2] Extração (IA) ─── Gemini traduz linguagem natural em condição verificável (JSON com schema)
        │              "até o fim do 1º tri de 2027" → DATE 2027-03-31
        │              "when we drop Python 3.8"     → DEPENDENCY_VERSION python ≥ 3.9
 [3] Verificador ───── checa a condição contra evidências reais: data de hoje, data do blame,
        │              versão do projeto, versões declaradas das dependências, estado da issue
        │              na API do GitHub                                   (determinístico, sem IA)
 [4] Relatórios ────── HTML para leitura, Markdown pronto para virar issue de auditoria
                       (checklist com responsável e evidência) e JSON
```

Cada item termina em um status:

| Status | Significado | Ação sugerida |
|---|---|---|
| `VENCIDO` | A condição escrita no código já foi satisfeita | Candidato a remoção (com revisão humana) |
| `JULGAMENTO` | Código provisório sem condição objetiva ("algumas releases") | Dono decide e registra um prazo |
| `NAO_VERIFICAVEL` | Há condição, mas faltou evidência (ex.: versão do Safari) | Completar a informação |
| `PENDENTE` | Condição objetiva ainda não satisfeita | Monitorar na próxima auditoria |
| `DESCARTADO` | Não é código temporário (falso positivo do scanner) | — |

**Por que a IA fica só na etapa 2:** interpretar texto livre, em inglês e português, com prazos
relativos, nomes de dependências e referências indiretas é onde regras fixas falham. Já decidir se
uma data passou ou se uma issue está fechada é objetivo — e por isso é feito por código, de forma
rastreável. A IA nunca decide sozinha que algo pode ser removido.

## Como executar

Requisitos: **Python 3.10+** e **git**. Nenhuma biblioteca externa.

```bash
# 1. cria o projeto legado simulado (com histórico git retrodatado) e o gabarito
python3 examples/criar_exemplo.py

# 2. auditoria SEM IA (linha de base por expressões regulares)
python3 -m staleguard audit examples/siga-loja --no-ai -v

# 3. auditoria COM IA (precisa da chave do Gemini, veja abaixo)
python3 -m staleguard audit examples/siga-loja -v

# 4. mede a qualidade da extração: IA x heurística contra o gabarito anotado à mão
python3 -m staleguard evaluate examples/siga-loja --gabarito examples/gabarito.json

# testes automatizados (IA e GitHub simulados, sem rede)
python3 -m unittest discover -s tests -v
```

Os relatórios ficam em `staleguard-report/` (`relatorio.html`, `issue.md`, `auditoria.json`).
Para auditar outro projeto, troque o caminho: `python3 -m staleguard audit /caminho/do/repo -v`.

Opções úteis: `--today AAAA-MM-DD` (data de referência fixa, para reprodutibilidade),
`--project-version X` (se não houver `pyproject.toml`/`package.json`/`VERSION`),
`--github-repo owner/repo` (issues citadas só como `#123`), `--offline` (não consulta o GitHub).

### Chave do Gemini (gratuita)

1. Crie uma chave em <https://aistudio.google.com/apikey>.
2. Copie `.env.example` para `.env` e cole a chave em `GEMINI_API_KEY=` (o `.env` está no
   `.gitignore` e **não** deve ir para o repositório).

As respostas da IA são guardadas em `examples/siga-loja/.staleguard_cache.json`, então rodar de novo
não gasta cota e produz o mesmo resultado.

## Serviços e modelos de IA utilizados

- **Google Gemini API** (`generativelanguage.googleapis.com`), modelo configurável por
  `GEMINI_MODEL` (padrão `gemini-flash-latest`). Se o modelo estiver sobrecarregado ou indisponível,
  a ferramenta tenta `gemini-3-flash-preview`, `gemini-3.5-flash-lite` e `gemini-flash-lite-latest`; o
  relatório registra quais modelos responderam. Na demonstração do vídeo responderam
  `gemini-3-flash-preview` e `gemini-3.5-flash-lite`. Saída estruturada com `responseSchema` e
  `temperature = 0`.
- **Gemini TTS** (`gemini-3.8-flash-tts`) apenas para a narração do vídeo de apresentação.
- **API pública do GitHub** (sem IA) para consultar o estado de issues.

## Relação com a disciplina

- **Identificação de dívida técnica:** SATD em comentários; o scanner coleta, a IA classifica o tipo
  (workaround, compatibilidade, migração, depreciado, experimento, teste, código morto).
- **Gestão e monitoramento (TDI):** cada item vira um registro com condição, localização, evidência,
  responsável sugerido (git blame) e remediação — o formato de auditoria da issue do VS Code.
- **Priorização:** separar o que *já venceu* do que ainda está no prazo direciona o esforço para
  remoções com evidência, sem precisar de julgamento para cada linha.
- **Governança e prevenção:** pode rodar no CI como *alerta* (não bloqueio) e alimentar uma revisão
  periódica de saúde técnica; itens em `JULGAMENTO` mostram onde falta um prazo explícito.
- **Evolução de legado e refatoração segura:** a ferramenta aponta, mas não remove. A remoção deve
  passar por testes e revisão, preservando o comportamento.

## Limitações e riscos

- **A IA pode errar a interpretação** (data, versão ou dependência erradas). Por isso o relatório
  mostra o comentário original ao lado da interpretação, a evidência usada e a confiança, e o
  comando `evaluate` mede a taxa de acerto contra um gabarito.
- **"Vencido" não significa "seguro remover":** a condição escrita pode estar desatualizada (ex.: o
  bug voltou, ou a issue foi fechada sem correção). A remoção exige revisão humana e testes.
- O scanner só olha comentários de linha (`#`, `//`, `--`, `/* */`); docstrings e documentação
  externa ficam de fora.
- Dependências fora dos manifestos (navegadores, sistemas operacionais) aparecem como
  `NAO_VERIFICAVEL`.
- O código e os comentários são enviados ao serviço de IA: em sistemas confidenciais seria preciso
  um modelo local ou contrato adequado.
- O projeto de exemplo é **simulado** e pequeno (17 comentários anotados); os números do `evaluate`
  não generalizam para qualquer base de código.

## Funcionalidades planejadas (NÃO implementadas)

- Abrir automaticamente a issue de auditoria no GitHub a partir do `issue.md`.
- Execução no CI comparando a auditoria atual com a anterior (itens novos e itens que venceram).
- Abrir PR de remoção sugerida para itens `VENCIDO`, rodando os testes do projeto antes.

## Estrutura

```
staleguard/
  scanner.py              etapa 1 — coleta de comentários + git blame
  extractor_ai.py         etapa 2 — cliente do Gemini, prompt, schema e cache
  extractor_heuristic.py  linha de base sem IA (expressões regulares)
  verifier.py             etapa 3 — verificação determinística das condições
  report.py               etapa 4 — HTML, Markdown e JSON
  cli.py                  comandos audit e evaluate
examples/
  criar_exemplo.py        gera o projeto legado simulado "siga-loja"
  gabarito.json           anotação manual usada pelo evaluate
tests/                    testes automatizados
```
