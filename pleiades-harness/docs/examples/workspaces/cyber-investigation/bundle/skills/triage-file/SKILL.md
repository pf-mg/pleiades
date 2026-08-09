---
name: triage-file
description: Realiza triagem inicial, local e read-only de um arquivo, preservando a evidência e separando observações de hipóteses.
version: 0.1.0
---

# Triagem inicial de arquivo

Use esta skill quando o usuário pedir para identificar, caracterizar ou fazer a triagem
inicial de um arquivo potencialmente relevante.

## Procedimento

1. Confirme qual é o caminho relativo do arquivo dentro do projeto.
2. Chame `cyber_file_triage` antes de interpretar o conteúdo.
3. Registre como **observações** apenas o que a ferramenta retornou: tamanho, assinatura,
   hashes, entropia e amostra de strings.
4. Se as strings contiverem material que possa incluir indicadores, chame `cyber_ioc` com a
   operação `extract` sobre o trecho relevante.
5. Separe a resposta em:
   - observações determinísticas;
   - inferências, com a razão;
   - hipóteses a verificar;
   - limitações;
   - próximos exames recomendados.
6. Cite o caminho relativo e o SHA-256 em qualquer achado produzido.

## Restrições

- Nunca escreva, renomeie, mova ou execute o arquivo analisado.
- Não conclua que um arquivo é benigno apenas porque a triagem não encontrou algo suspeito.
- Não invente tipo, conteúdo ou comportamento que as ferramentas não tenham demonstrado.
- Não envie hashes, strings ou arquivos a serviços externos nesta versão.
