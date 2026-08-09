---
name: investigate-ioc
description: Extrai, normaliza e organiza IOCs localmente, sem enriquecimento externo ou atividade de rede.
version: 0.1.0
---

# Investigação local de IOC

Use esta skill quando o usuário fornecer IP, domínio, URL, e-mail ou hash, ou pedir para
extrair indicadores de um texto.

## Procedimento

1. Chame `cyber_ioc` com `operation: extract` para obter indicadores normalizados.
2. Preserve separadamente o valor observado e o valor normalizado quando a diferença for
   relevante para a análise.
3. Remova duplicatas somente após a normalização.
4. Agrupe os resultados por tipo: IP, domínio, URL, e-mail e hash.
5. Para compartilhar indicadores de forma segura em texto, chame `cyber_ioc` com
   `operation: defang`.
6. Informe claramente que esta versão não consultou fontes externas e, portanto, não atribui
   reputação, propriedade ou maliciosidade ao indicador.

## Restrições

- Não resolva DNS, não acesse URLs e não consulte APIs externas.
- Não classifique um indicador como malicioso apenas por sua presença no material.
- Não refangue um indicador salvo se o usuário pedir explicitamente ou isso for necessário
  para uma análise local controlada.
