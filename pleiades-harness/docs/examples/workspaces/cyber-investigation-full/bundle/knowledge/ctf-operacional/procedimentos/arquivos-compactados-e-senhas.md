---
type: pop
title: "POP 09 — Arquivos compactados e senhas"
description: "Trata arquivos protegidos em CTF com enumeração segura, pistas contextuais e ataques de senha proporcionais e autorizados."
tags: [zip, arquivo, senha, john, hashcat]
timestamp: 2026-08-09T00:00:00Z
---

# POP 09 — Arquivos compactados e senhas

## Procedimento

1. Liste o conteúdo sem extrair e identifique formato, método de compressão e criptografia.
2. Teste integridade do contêiner e registre nomes, tamanhos, timestamps e comentários.
3. Procure senhas candidatas no enunciado, metadados e camadas anteriores.
4. Estime o espaço de busca. Prefira lista curta e contextual a brute force amplo.
5. Quando necessário, extraia o material de verificação com ferramenta apropriada e registre
   tipo de hash/modo; não assuma MD5 por causa de um fragmento de 32 hexadecimais.
6. Execute ataque apenas contra o contêiner fornecido e dentro do orçamento definido.
7. Extraia em diretório isolado, neutralizando caminhos absolutos e `../`.
8. Faça intake de cada arquivo extraído; não execute binários.

## Critérios de parada

- custo excede o orçamento do exercício;
- algoritmo ou modo não é suportado pela ferramenta;
- a lista usada não tem relação defensável com o desafio;
- a operação começa a envolver credenciais de sistema ou serviço real.

Um arquivo de áudio extraído segue para [áudio e espectrograma](audio-e-espectrograma.md).

