---
type: "Explanation"
title: "Caminhos de inferência e sigilo"
description: "Por que o PLEIADES Harness trata a origem da resposta como informação de primeira classe na interface."
tags: ["explanation", "sigilo", "inferencia", "governanca"]
timestamp: "2026-08-05T00:00:00-03:00"
diataxis: "explanation"
---

# Caminhos de inferência e sigilo

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

## O que esta página deve conter

* o problema: num chat comum, o usuário não sabe onde seu dado foi parar;
* os cinco caminhos e o que cada um implica em termos de saída de dados;
* por que mecanismo (`InferencePath`) e custódia (`TrustZone`) são eixos separados depois de `openai_compat` — o mesmo protocolo pode apontar para esta máquina, uma máquina institucional ou um destino externo;
* por que `machine` é verificado por loopback, enquanto `institutional` e `external` são declarações auditáveis corroboradas, mas não inferidas, pela rede;
* por que o caminho e a zona são exibidos na sessão, na mensagem e no seletor — e não só nas configurações;
* por que o streaming difere por caminho, e por que a degradação é sinalizada em vez de escondida;
* o perfil de sigilo como teto, não como preferência;
* o que ainda não está resolvido (contrato do OpenShift AI, degradação do cofre quando o chaveiro do SO não está disponível e verificação OpenAI-compat contra intranet real).

## O que não pertence a esta página

* passo a passo — isso é [Guia](../guias/index.md);
* descrição exaustiva de campos — isso é [Referência](../referencia/index.md);
* detalhe de implementação que muda a cada sprint.

## Fontes no repositório

* `docs/desktop-harness-requirements-v3b.md` §5, §10A, §15
* `docs/analise-usos-reais.md` §8 (onde a brecha de sigilo realmente estava)
* `docs/feature-f16-provedores-openai-compat.md` §2–§6

## Critérios de pronto

* é compreensível longe do teclado, sem o produto aberto;
* admite ao menos uma alternativa considerada e por que foi descartada;
* aponta as specs de origem em `docs/` para quem quiser o histórico.

---

↑ [Explicação](index.md)
