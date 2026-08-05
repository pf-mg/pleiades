---
type: "How-to Guide"
title: "Conectar um provedor compatível com a API OpenAI"
description: "Como adicionar ao PLEIADES Harness um servidor vLLM, llama.cpp, LM Studio ou Ollama com API compatível com OpenAI."
tags: ["how-to", "openai-compat", "provedores", "modelos", "sigilo"]
timestamp: "2026-08-05T00:00:00-03:00"
diataxis: "how-to"
audiencia: "usuario, operador-de-nodo, administrador"
---

# Conectar um provedor compatível com a API OpenAI

> **Ficha de escopo.** Página proposta, ainda não escrita. Este bloco define o que ela
> deve conter e desaparece quando o texto final for redigido.

**Pergunta do leitor:** *Tenho acesso a um servidor vLLM, llama.cpp, LM Studio ou Ollama. Como faço os modelos dele aparecerem no harness sem perder a governança de sigilo?*

## O que esta página deve conter

* abrir **Configurações → Provedores de modelos** e adicionar nome, URL, runtime e token opcional;
* escolher a zona de confiança pela custódia real do servidor: `machine`, `institutional` ou `external`;
* explicar, durante o passo correspondente, que `machine` exige loopback (`127.0.0.1`, `::1` ou `localhost`) e que os avisos sobre IP público/privado corroboram, mas não substituem, a declaração;
* usar **Testar** e interpretar sucesso, autenticação inválida, servidor indisponível e provedor sem modelos;
* em URLs HTTPS com certificado interno, verificar o fingerprint fora de banda, fixar o certificado e reativar o provedor somente após confirmar uma troca legítima;
* atualizar o inventário, reconhecer o grupo do provedor e o selo de zona no seletor de modelos;
* diagnosticar por que um modelo não aparece: provedor desabilitado, indisponível, suspenso, barrado pelo perfil de sigilo ou sem resposta válida em `/v1/models`;
* registrar a migração automática de uma configuração antiga do LM Studio no primeiro boot após a atualização.

## O que não pertence a esta página

* justificativa do modelo de dois eixos — link para [Caminhos de inferência e sigilo](../../explicacao/caminhos-de-inferencia-e-sigilo.md);
* catálogo exaustivo dos contratos — link para [Modelos e caminhos de inferência](../../referencia/contratos/modelos-e-caminhos-de-inferencia.md);
* instruções para configurar o próprio servidor vLLM, llama.cpp, LM Studio ou Ollama.

## Fontes no repositório

* `docs/feature-f16-provedores-openai-compat.md`
* `apps/desktop/src/renderer/components/ProvidersSection.tsx`
* `apps/desktop/src/main/providerRegistry.ts`
* `packages/core/src/openai-compat.ts`

## Critérios de pronto

* o percurso foi testado com um servidor real, incluindo inventário e um turno de chat;
* deixa explícito que a verificação de intranet/TLS real ainda está pendente enquanto `docs/feature-f16-provedores-openai-compat.md` §16.6 assim registrar;
* os rótulos citados batem com os da interface em pt-BR.

---

↑ [Guias — instalação e conexão](index.md)
