# cyber_file_triage

Triagem determinística e somente leitura de um arquivo do workspace. Calcula hashes em
streaming, mede entropia de Shannon, reconhece algumas assinaturas comuns e devolve uma
amostra limitada de strings ASCII.

A ferramenta não executa, descompacta, repara nem altera o arquivo. A identificação por
assinatura é uma indicação inicial e não substitui parsers especializados.

Teste isolado:

```bash
node --test run.test.mjs
```
