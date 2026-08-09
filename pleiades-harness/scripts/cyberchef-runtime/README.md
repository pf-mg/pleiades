# Runtime Node oficial do CyberChef

Esta pasta produz um único `tar.gz` portátil para o Pack v2. O artefato contém a API Node
oficial do CyberChef 11.3.0 e sua árvore de produção, sem executar scripts de instalação na
máquina que importa o Workspace.

O `package-lock.json` fixa versões e integridades do npm. O build usa Node 24, aplica dois
ajustes de compatibilidade necessários à distribuição Node oficial, remove somente conteúdo
de build/teste conhecido, executa smoke tests e gera um TAR USTAR determinístico aceito pelo
extrator interno do Harness. O arquivo `THIRD_PARTY_PACKAGES.json` inventaria versões e
licenças declaradas; os arquivos de licença publicados pelos pacotes permanecem no runtime.

## Construir

Com Node 24:

```bash
npm run cyberchef:runtime:build
```

Saídas:

- `dist/cyberchef-node-runtime-11.3.0-pleiades.1.tar.gz`;
- o sidecar `.tar.gz.json`, com SHA-256, tamanho, versões, patches e resultado do smoke test.

O build usa `npm ci --omit=dev --ignore-scripts`. A saída é atômica e não sobrescreve um
artefato existente; remova ou preserve deliberadamente a versão anterior antes de reconstruir.

## Verificar pelo caminho real do Pack v2

```bash
npm run cyberchef:runtime:verify-pack -- dist/cyberchef-node-runtime-11.3.0-pleiades.1.tar.gz
```

Essa verificação injeta o arquivo como uma resposta HTTPS local, passa por download lógico,
checagem de tamanho e SHA-256, extrator TAR seguro, cache e ativação do Pack v2. Só então
carrega a entrada resolvida e confirma que as 502 operações são catalogadas e que uma receita
`From Base64` produz `PLEIADES`.

## Publicação

Os binários públicos ficam no repositório dedicado
[`agnoldo/pleiades-runtime-artifacts`](https://github.com/agnoldo/pleiades-runtime-artifacts),
separados do código-fonte privado. A versão atual está na Release
[`cyberchef-node-runtime-v11.3.0-pleiades.1`](https://github.com/agnoldo/pleiades-runtime-artifacts/releases/tag/cyberchef-node-runtime-v11.3.0-pleiades.1),
e `url`, `sha256` e `size_bytes` estão fixados no `pack.json` de
`cyber-investigation-full` junto da entrada gerenciada `node_entry`.

Não substitua um anexo existente: o Pack trata URL, tamanho e SHA-256 como identidade de
conteúdo. Qualquer reconstrução alterada deve receber uma nova versão PLEIADES e uma nova
Release, mesmo que a versão upstream do CyberChef continue a mesma.

Não faça upload de uma construção que não tenha passado pelo verificador do Pack v2. Alterar
lockfile, patches, poda, versão do Node ou formato do arquivo exige uma nova versão PLEIADES
do runtime e novos hash/tamanho.

Antes de cada publicação, execute também:

```bash
npm run cyberchef:runtime:audit
```

Na auditoria de 2026-08-09, a árvore oficial fixada não apresentou achados altos ou críticos,
mas apresentou 20 moderados e 4 baixos. Os moderados propagam principalmente um parser
`file-type` antigo pelo Jimp; operações de imagem do Jimp não pertencem à allowlist headless.
O `Detect File Type` permitido é a implementação própria por assinaturas do CyberChef. Ainda
assim, o resultado deve ser reavaliado a cada release e não é correto anunciar “zero CVEs”.
