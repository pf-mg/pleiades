# obsidian_ler_nota

Spike da F12 Fase 0: lê uma nota do vault Obsidian do projeto via CLI oficial
(`obsidian read file=<nome>` ou `path=<caminho>`), somente leitura, com conteúdo
truncado em 60 mil caracteres para não inflar o contexto.

Mesmas pré-condições e configuração de `obsidian_buscar_notas` (app aberto, instalador
atualizado, `vault` fixado na configuração). Caminhos com `..` ou absolutos são
rejeitados antes do spawn.
