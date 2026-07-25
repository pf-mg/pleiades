# Memorando de decisão: runtime do PLEIADES Desktop Harness (Python vs Node/TS)

Data: 2026-06-24 (status revisado em 2026-07-25)
Status: **decidido — Opção B (Node/TypeScript + Electron)**. Documento histórico: registra
o racional da escolha, não uma decisão pendente. A opção B está em produção desde então —
Electron 38 (Node 22.22), React e Pi embutido como CLI Node. Ver
`embedded-pi-spec.md` §2 para a restrição de runtime que fixou a versão do Electron.
Decisão tomada: em que linguagem/runtime construir o aplicativo desktop harness.
Documentos relacionados: `desktop-harness-requirements.md` (v1), `desktop-harness-requirements-v2.md` (v2).

## 1. A decisão

O harness desktop é greenfield (`pleiades-node/app/desktop_ui.py` é um placeholder vazio). Antes de detalhar a especificação, precisamos fixar o runtime do app, porque isso muda empacotamento, UI, contratação/alocação de time e a forma de integrar o Pi.

Duas opções principais:

- **Opção A (v2):** desktop em **Python** (PySide6 ou NiceGUI) + Pi como **subprocesso Node** via RPC JSONL.
- **Opção B (v3):** desktop em **Node/TypeScript** (Electron ou web+Node) + Pi nativo (SDK in-process ou subprocesso Node).

## 2. A premissa que muda tudo: o Pi já fixa a camada agentica em TypeScript

O Pi (pi.dev / earendil-works/pi) é Node/TS e seu modelo de extensões/skills é TypeScript. Ao adotá-lo:

1. **Skills/extensões são TS** — nos dois cenários (A e B). Escolher Python no desktop **não** dá skills em Python.
2. **Código de domínio do usuário (forense, parsing, hashing) roda como ferramenta por subprocesso** — na linguagem que for, chamado igualmente por um harness Python ou Node. A linguagem do harness não dita a linguagem da ferramenta.
3. **O agente (loop LLM + tools) roda dentro do Pi (Node)** nos dois casos.

Conclusão: o argumento "ecossistema Python" — premissa central do v1 — quase não compra nada depois que o Pi entra. A decisão real é sobre **UI, contagem de runtimes e capacidade do time**, não sobre a linguagem dos agentes.

Observação importante: o **PLEIADES Server permanece Python** independentemente da escolha. O desktop fala com ele por **HTTP**, sem compartilhar código. "Consistência de ecossistema" aqui é contrato HTTP, não biblioteca compartilhada.

## 3. Critérios de decisão

1. Contagem e peso de runtimes embarcados (empacotamento, RF-020).
2. Aderência ao "feel" Codex/Claude Code (UI de chat com streaming, diffs).
3. Acoplamento e robustez na integração com o Pi (RF-008).
4. Reuso de código v0 e de bibliotecas Python de domínio.
5. **Capacidade e apetite do time** (fator humano, não técnico).
6. Risco de longo prazo / manutenibilidade.

## 4. Comparativo

| Critério | Opção A — Python + Pi subprocesso (v2) | Opção B — Node/TS + Pi nativo (v3) |
|---|---|---|
| Runtimes embarcados | **Python + Node (2)** | **Node (1)** |
| Peso/empacotamento | Maior (dois runtimes) | Menor (um runtime) |
| Integração com Pi | Subprocesso + RPC JSONL (ponte entre linguagens) | SDK in-process *ou* subprocesso Node (mesmo runtime) |
| Skills/extensões | TS (no Pi) | TS (no Pi) — nativo, sem ponte |
| UI estilo Codex | PySide (mais trabalho) ou NiceGUI (web via Python) | Electron/web (terreno natural do feel Codex) |
| Streaming local (via Pi) | Sim (eventos do Pi traduzidos via RPC) | Sim (eventos do Pi, in-process ou RPC) |
| Reuso de código v0 | `ollama_security`, `sanitizer`, `config` (~200 linhas) | Reimplementar essas ~200 linhas em TS |
| Bibliotecas Python de domínio (forense/PDF) | Disponíveis no mesmo runtime | Disponíveis como tool/subprocesso (sob demanda) |
| PLEIADES Server | Python, via HTTP (sem reuso de código) | Python, via HTTP (sem reuso de código) |
| Robustez (falha do Pi) | Isolada por subprocesso | Isolada por subprocesso (recomendado mesmo em Node) |
| Risco de acoplamento ao Pi | Baixo (RPC desacopla) | Médio se in-process; baixo se subprocesso + adapter |

## 5. Análise por critério

### Runtimes e empacotamento

A vence só quando o desktop **não** precisa de Node — mas ele precisa, por causa do Pi. Então A embarca **dois** runtimes; B embarca **um**. B é estritamente melhor aqui. (Em B, mesmo rodando o Pi como subprocesso para robustez, é Node-sobre-Node: um runtime a embarcar.)

### "Feel" Codex/Claude Code

Esses produtos são apps web-tech (Electron). B está no terreno natural. Em A, PySide consegue chat+markdown+streaming, mas com mais esforço e menos polimento; o NiceGUI dá UI web a partir de Python, atenuando a desvantagem estética — porém **não** resolve a contagem de runtimes (ainda carrega Node pelo Pi).

### Integração com o Pi e robustez

RF-008 exige que a falha do Pi não derrube o app — mais fácil com isolamento de processo. Recomenda-se **manter o `PleiadesHarnessAdapter` e rodar o Pi como subprocesso nos dois cenários**, evitando acoplamento a internals instáveis do Pi (alerta já presente no v1). A diferença é que em B isso custa um runtime, e em A custa dois.

### Reuso de código

O reuso de Python do v0 é pequeno (~200 linhas: segurança do Ollama, sanitizer, config) e facilmente reescrito em TS. Não é argumento forte para A. O PLEIADES Server (o grosso do Python) é processo separado e não é reusado por nenhuma das opções.

### Capacidade do time — o fator decisivo

Este é o ponto que **não se decide pelo código**. Se o time é Python puro e sem apetite por TS/Electron, A reduz risco de execução, ao custo de dois runtimes e UI mais trabalhosa. Se o time topa (ou já sabe) TS/Electron, B é tecnicamente superior em quase todos os critérios.

## 6. Riscos

**Opção A (Python):**
- Dois runtimes para empacotar, assinar, atualizar e depurar por plataforma.
- Ponte Python↔Node (RPC) é uma superfície a versionar e testar.
- UI estilo Codex exige mais esforço (mitigável com NiceGUI).

**Opção B (Node/TS):**
- Curva/contratação se o time é Python.
- Se usar Pi in-process, maior exposição a mudanças do Pi (mitigável mantendo subprocesso + adapter).
- Bibliotecas de domínio Python passam a ser tools sob demanda (exige um runner Python opcional quando uma skill/tool Python for invocada — não embarcado por padrão).

## 7. Recomendação

**Preferência técnica: Opção B (v3, Node/TS)** — porque o Pi já fixa a camada agentica/skills em TS, B resolve genuinamente a contagem de runtimes, está no terreno natural do feel Codex, e o custo de descartar código é ~zero (desktop é greenfield).

**Condição:** adotar B somente se o time puder assumir TS/Electron com conforto. Caso contrário, **Opção A (v2) permanece viável** — mais pesada, porém sólida e mais próxima da expertise atual.

Em ambos os casos, manter: PLEIADES Server em Python (separado, via HTTP); Pi como subprocesso isolado atrás do `PleiadesHarnessAdapter`; código de domínio Python como ferramentas sob demanda.

## 8. Pergunta que decide

Qual é a capacidade/apetite do time para TypeScript + Electron (ou web+Node)?

- Confortável / já domina → seguir **B (escrever v3)**.
- Python puro, sem apetite por TS → seguir **A (refinar v2)**.

## 9. Próximos passos

- Decidida a opção, produzir a especificação correspondente (v3 em Node/TS, ou refino do v2 em Python).
- Em qualquer caso, definir o contrato do `PleiadesHarnessAdapter` (eventos Pi↔PLEIADES) como artefato versionado e testável.
- Validar empacotamento de prova de conceito (Pi subprocesso + chat local com streaming) na plataforma piloto antes de comprometer a fase 2.
