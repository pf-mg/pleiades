# Identidade visual do Pleiades

Este documento descreve a identidade visual oficial do Pleiades e como aplicá-la. O guia completo, com exemplos, está em `pleiades-brand-guide.html`.

## Decisão de aprovação

A **Constelação Fiel** foi aprovada definitivamente como símbolo oficial do Pleiades. Os outros conceitos estudados (Monograma Estelar e Glifo Técnico) foram descartados e removidos do guia. Os arquivos oficiais estão em `docs/brand/assets/`.

A marca oficial vive em `docs/brand/assets/`. O ícone antigo `docs/presentations/assets/pleiades-icon.svg` foi removido. As apresentações em `docs/presentations` usam a marca oficial (`../brand/assets/symbol-light.svg`), e novas apresentações devem usar a identidade nova.

## Conceito

O nome vem das Plêiades (as Sete Irmãs), aglomerado estelar da constelação de Touro. O símbolo desenha as sete estrelas nas posições reais do aglomerado, ligadas por linhas finas. **Alcyone**, a estrela mais brilhante, aparece em destaque: dourado mais claro, tamanho maior e um halo suave.

Todas as estrelas são douradas. Não há ciano nem azul na marca. A marca é reconhecível sem letras, e a mesma geometria serve ao símbolo, ao favicon e à logomarca.

## Arquivos em `assets/`

| Arquivo | Quando usar |
|---|---|
| `symbol-dark.svg` | Símbolo isolado sobre fundo escuro. Use quando o nome já aparece por perto ou quando o espaço é pequeno. |
| `symbol-light.svg` | Símbolo isolado sobre fundo claro. |
| `favicon-dark.svg` | Aba do navegador e ícones pequenos (16, 32 e 48 px) em contexto escuro. Versão simplificada: linhas mais grossas e estrelas maiores. |
| `favicon-light.svg` | Favicon em contexto claro. |
| `logo-dark.svg` | Logomarca horizontal (símbolo + "Pleiades") sobre fundo escuro. Cabeçalhos, documentos, apresentações. |
| `logo-light.svg` | Logomarca horizontal sobre fundo claro. |
| `logo-vertical-dark.svg` | Logomarca vertical sobre fundo escuro. Capas e espaços mais altos que largos. |
| `logo-vertical-light.svg` | Logomarca vertical sobre fundo claro. |
| `pleiades-tokens.css` | Variáveis CSS de cores, raios, espaçamentos e fontes. Importe no site e no programa para manter a consistência. |

O modo escuro é o principal. Use as versões `light` somente sobre fundo claro.

## Paleta

Valores conforme `assets/pleiades-tokens.css`.

### Modo escuro

| Nome | Token | HEX | Função |
|---|---|---|---|
| Preto de fundo | `--color-black-bg` | `#0B0C0E` | Fundo principal |
| Dourado primário | `--color-gold-primary` | `#D4AF37` | Cor de marca, ações e destaques |
| Ciano de acento | `--color-cyan-accent` | `#3FD0E0` | Somente interface: foco, links e dados |
| Branco-quente | `--color-warm-white` | `#F5F1E8` | Texto corrente |
| Cinza neutro 1 | `--color-gray-neutral-1` | `#8A8D93` | Texto secundário e legendas |
| Cinza neutro 2 | `--color-gray-neutral-2` | `#45484E` | Bordas e divisores. Nunca texto |

### Semânticas

| Nome | Token | HEX | Função |
|---|---|---|---|
| Sucesso | `--color-success` | `#3FAE6A` | Confirmação e estado concluído |
| Alerta | `--color-warning` | `#E0A83F` | Atenção |
| Erro | `--color-error` | `#D1453B` | Ícone, borda e preenchimento. Não use como texto |
| Erro (texto) | `--color-error-text` | `#E5584D` | Mensagem de erro como texto sobre fundo escuro |
| Informação | `--color-info` | `#3F8FD0` | Avisos informativos |

### Gradiente

`--gradient-stellar`: de `#0B0C0E` até `#2A2410`, a 160°.

### Modo claro

| Nome | Token | HEX | Função |
|---|---|---|---|
| Fundo claro | `--color-light-bg` | `#F7F5F0` | Fundo principal |
| Tinta | `--color-ink-on-light` | `#1A1B1E` | Texto corrente |
| Cinza sobre claro | `--color-gray-on-light` | `#5B5E64` | Texto secundário |
| Dourado sobre claro | `--color-gold-on-light` | `#856A1A` | Dourado com contraste de 4,73:1 sobre o fundo claro |
| Ciano sobre claro | `--color-cyan-on-light` | `#0E7480` | Acento de interface, 5,03:1 sobre o fundo claro |

Todo texto corrente tem contraste mínimo de 4,5:1 (WCAG 2.1).

## Tipografia

As fontes são carregadas de `docs/presentations/assets/` (arquivos locais).

| Função | Fonte | Token |
|---|---|---|
| Títulos | Fraunces | `--font-display` |
| Texto corrente | Hanken Grotesk | `--font-body` |
| Código, HEX e dados | JetBrains Mono | `--font-mono` |

Se uma fonte não carregar, o CSS usa Georgia (serifada), Segoe UI (sem serifa) ou Consolas (monoespaçada).

Escala tipográfica:

| Nível | Fonte | Tamanho | Peso |
|---|---|---|---|
| Display | Fraunces | 56 px | 600 |
| H1 | Fraunces | 40 px | 600 |
| H2 | Fraunces | 28 px | 560 |
| Corpo | Hanken Grotesk | 17 px | 400 |
| Legenda | Hanken Grotesk | 13 px | 500 |
| Código | JetBrains Mono | 14 px | 400 |

## Regras de uso

- **Área de respiro:** `x = ½A`, em que `A` é a altura da constelação, da ponta da estrela mais alta à ponta da mais baixa. Mantenha essa margem livre de texto, bordas e outras imagens nos quatro lados.
- **Largura mínima:** 200 px para a logomarca horizontal e 120 px para a vertical. Abaixo disso, use o símbolo isolado ou o favicon.
- **Favicon:** use nos tamanhos 16, 32 e 48 px. Não use o símbolo completo em 16 px.
- **Ciano:** é somente acento de interface (foco do teclado, links, dados). Nunca aparece no símbolo, na logomarca nem no favicon.
- **Insígnias oficiais:** a identidade usa preto e dourado apenas como inspiração cromática. Não use brasão, emblema ou logotipo oficial da Polícia Federal, nem imite essas insígnias.
- **Texto:** o símbolo, a logomarca e o favicon não contêm o texto "Polícia Federal".

## Como abrir o guia

O guia é um arquivo HTML estático. Não precisa de servidor nem de build. Dê um duplo clique em `docs/brand/pleiades-brand-guide.html` ou, no PowerShell, na raiz do repositório:

```powershell
Start-Process docs\brand\pleiades-brand-guide.html
```

## Como rodar os testes

Os testes usam apenas o Node.js (`node:test`), sem dependências. Na raiz do repositório:

```powershell
node --test "docs/brand/tests/*.test.mjs"
```
