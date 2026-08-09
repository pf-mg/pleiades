---
type: pop
title: "POP 04 — Codificações, cifras e camadas"
description: "Identifica e desfaz cadeias de Base64, hexadecimal, URL encoding, ROT, XOR e criptografia simétrica sem confundir encoding com cifra."
tags: [base64, hexadecimal, rot, xor, aes, rc4]
timestamp: 2026-08-09T00:00:00Z
---

# POP 04 — Codificações, cifras e camadas

## Classificação inicial

| Sinal | Hipótese inicial | Validação |
|---|---|---|
| somente `0-9a-f`, comprimento par | hexadecimal | decodificar e inspecionar bytes |
| alfabeto Base64, grupos de quatro, `=` final possível | Base64 | decodificar e verificar estrutura |
| muitos `%HH` | URL encoding | decodificar uma vez e comparar |
| letras deslocadas, pontuação preservada | ROT/Caesar | testar poucos deslocamentos e linguagem |
| saída aparentemente aleatória após decoding | compressão, XOR ou cifra | medir estrutura, buscar chave/IV/modo |

## Procedimento

1. Normalize apenas quebras de linha comprovadamente externas ao dado; preserve uma cópia literal.
2. Aplique **uma transformação por etapa** e registre entrada, operação, argumentos e saída.
3. Depois de cada etapa, procure magic bytes, texto coerente, JSON, URL, chave, IV, modo ou instrução.
4. Se a saída nomear outra transformação, trate-a como pista e valide antes de prosseguir.
5. Para AES, registre representação da chave e IV, modo, padding e codificação de entrada/saída.
6. Para XOR, teste chave conhecida ou inferida do enunciado; brute force só quando o espaço é
   explicitamente pequeno e autorizado.
7. Confirme pela transformação inversa ou por estrutura inequívoca.

## Armadilhas

- Um hash não é reversível por decodificação; pode funcionar como identificador ou pista para uma senha.
- ECB ignora IV; se uma receita exigir IV em ECB, reveja os parâmetros.
- Texto legível parcial pode ser falso positivo.
- Não cole material sensível em decodificadores públicos.

Para execução reproduzível, use [CyberChef offline e headless](cyberchef-offline-headless.md).

