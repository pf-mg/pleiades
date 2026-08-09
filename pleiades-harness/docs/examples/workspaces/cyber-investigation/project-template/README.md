# Cyber Case

Template mínimo de caso para o Workspace Cyber Investigation.

```text
evidence/    evidência original, somente leitura
derived/     artefatos derivados
findings/    achados com referências à evidência
notes/       notas de trabalho
reports/     relatórios aprovados
tool-runs/   registros exportados de execuções
exports/     material preparado para saída do projeto
```

Preencha [`case.json`](case.json) e copie os artefatos originais para `evidence/` por um
procedimento adequado à sua cadeia de custódia. O template, sozinho, não implementa aquisição
forense nem bloqueio físico de escrita.
