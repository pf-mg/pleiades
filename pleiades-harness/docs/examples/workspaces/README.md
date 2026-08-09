# Exemplos de Workspaces

Esta pasta reúne composições experimentais de ambientes especializados construídas apenas
com as superfícies de extensão do PLEIADES Harness.

| Exemplo | Estado | Escopo inicial |
|---|---|---|
| [`cyber-investigation`](cyber-investigation) | v0.1 experimental | Assistente, skills, ferramentas locais read-only e template de caso |
| [`cyber-investigation-full`](cyber-investigation-full) | v1.2 operacional | Pack v2, CyberChef visual + headless oficiais, YARA-X gerenciado, triagem, IOCs, timeline, relatório e wiki OKF de Workspace |

Um exemplo pode combinar bundle de recursos, template de projeto e receita de configuração.
Isso não significa que exista um formato importável de Workspace: quando houver apenas um
descritor `workspace.example.json`, ele é documentação da composição. Os recursos executáveis
viajam pelos formatos já suportados pelo Harness.
