---
type: "Tutorial"
title: "Sua primeira conversa governada"
description: "Tutorial de introdução ao PLEIADES Desktop: instalar, escolher um modelo local e conversar vendo por onde o dado passou."
tags: ["tutorial", "onboarding", "local_only"]
timestamp: "2026-08-05T00:00:00-03:00"
diataxis: "tutorial"
audiencia: "usuario"
---

# Sua primeira conversa governada

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

**Pergunta do leitor:** *Nunca usei o Pleiades. O que ele faz, afinal?*

## O que esta página deve conter

* abrir o app pela primeira vez e passar pelo onboarding (§12A.1);
* ler o painel de status: Ollama, Pi, PLEIADES Server e provedores OpenAI-compat configurados, com ação de recuperação quando algo falta;
* escolher um modelo local no seletor e reparar na cor/rótulo do caminho de inferência;
* fazer três perguntas de dificuldade crescente e observar o streaming;
* abrir a linha do tempo de auditoria e ver o registro do que acabou de acontecer;
* fechar com uma frase sobre o que o aluno acabou de aprender.

## O que não pertence a esta página

* opções e alternativas — o tutorial escolhe por quem aprende;
* explicação de arquitetura — link para a [Explicação](../explicacao/index.md) e siga;
* tabelas de parâmetros — isso é [Referência](../referencia/index.md).

## Fontes no repositório

* `README.md` (seção *Run* e tabela de capacidades)
* `docs/desktop-harness-requirements-v3b.md` §10A, §12A.1
* `apps/desktop/src/renderer/components/Onboarding.tsx`
* `docs/feature-f16-provedores-openai-compat.md` §15.2

## Critérios de pronto

* um iniciante conclui sozinho, sem consultar outra página;
* cada passo tem resultado observável descrito no texto;
* o percurso foi executado do zero numa máquina limpa antes de publicar.

---

↑ [Tutoriais](index.md)
