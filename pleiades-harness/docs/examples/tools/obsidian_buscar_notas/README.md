# obsidian_buscar_notas

Spike da F12 Fase 0 (`feature-f12-importacao-de-clis.md` §14): busca read-only no vault
Obsidian do projeto, via CLI oficial (`obsidian search … format=json`), exposta como tool
F7 comum sobre o protocolo stdin JSON.

- **Pré-condições:** aplicativo Obsidian **aberto** (a CLI é uma ponte para o app) e
  instalador do Obsidian atualizado — instaladores antigos respondem vazio pela ponte.
- **Vault fixo:** vem do campo de configuração `vault` (aba Ferramentas → Configurar);
  o modelo não escolhe outro vault. `binario` opcional aponta o executável fora do PATH.
- **Segurança:** `spawn` sem shell com argumentos `chave=valor` em posições separadas de
  argv; nenhum comando de escrita, `eval` ou dev é exposto por este pacote.
- **Saída:** resumo compacto para o modelo + tabela completa como artefato `data_table`
  (o campo de transparência mostra o comando executado).

Pacotes irmãos: `obsidian_ler_nota`, `obsidian_links_pendentes`.
