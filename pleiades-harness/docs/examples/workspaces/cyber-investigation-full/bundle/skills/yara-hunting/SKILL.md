---
name: yara-hunting
description: Varredura e desenvolvimento responsável de regras YARA-X.
version: 1.0.0
---

# YARA hunting

Use `yara_x_scan` com as regras iniciais apenas para triagem. Para regras do caso, crie uma
cópia em `notes/rules/`, inclua `description`, `author`, `date`, `reference` e `confidence`,
e prefira combinações distintivas a strings isoladas. Teste positivos e negativos. Registre
versão da regra e SHA-256 do alvo. Explique por que a condição casou; não reporte apenas o nome.
