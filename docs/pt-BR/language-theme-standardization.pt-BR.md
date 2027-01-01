# Idioma e tema do Painel
Tradução da seção "Language and theme of the Panel" de [operations.md](../operations.md). Em caso de divergência, vale o texto em inglês.

O Painel oferece quatro idiomas: inglês (Estados Unidos, `en-US`), português (Brasil, `pt-BR`), espanhol (Espanha, `es-ES`) e chinês simplificado (`zh-CN`). Textos, datas e números seguem o idioma em uso, e o atributo `lang` da página recebe esse idioma.

- **Primeiro idioma.** O Painel usa o primeiro idioma da lista do navegador cujo subtag de idioma seja um dos quatro. Uma região sem suporte vale pelo subtag (`pt-PT` dá `pt-BR`, `en-GB` dá `en-US`, `es-MX` dá `es-ES`, `zh-TW` dá `zh-CN`). Quando nada confere, o Painel usa `en-US`.
- **Guardar só a diferença.** A escolha no seletor de idioma (cabeçalho, ao lado do botão de tema) é guardada no `localStorage` (`pleiades_language`) apenas quando difere do idioma que o navegador daria. Escolher de novo o idioma do navegador apaga a chave. Um valor guardado que não seja um dos quatro é ignorado e apagado.
- **Tema.** O botão de tema (sol e lua) acompanha a preferência de claro ou escuro do sistema até o usuário escolher o oposto. A escolha é guardada no `localStorage` (`theme`) com a mesma regra, e um pequeno script em linha aplica o tema antes da primeira pintura.
- **Revisão das traduções.** Os textos em espanhol e em chinês foram feitos por máquina e precisam de revisão por falante nativo. Veja [translation-review.md](../translation-review.md).
- **Substitui.** Isto substitui as regras de idioma da feature `worker-model-push-and-panel` (Requisito 25 e Requisito 28: só inglês e português, português como padrão, chinês removido). O Painel não abre mais em português por padrão.
