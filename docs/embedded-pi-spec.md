# Especificação — Pi embutido no PLEIADES Harness (movida)

**Status:** cópia removida em 2026-07-25 para eliminar duplicidade.

A referência canônica passou a ser
[`pleiades-harness/docs/embedded-pi-spec.md`](../pleiades-harness/docs/embedded-pi-spec.md).

Esta cópia estava defasada em 97 linhas em relação à canônica — faltava, entre outras
coisas, a **restrição crítica de runtime** verificada na implementação: o Pi 0.80.x exige
Node ≥ 22.19, o Electron 31 embute Node 20.18 e por isso o harness foi movido para o
Electron 38 (Node 22.22). Todo o conteúdo desta cópia existe, íntegro, na canônica; nada
foi perdido (o histórico anterior continua em `git log -- docs/embedded-pi-spec.md`).

Documentos que referenciavam este arquivo devem apontar para a versão em
`pleiades-harness/docs/`.
