# Base de conhecimento de Workspace

[`ctf-operacional`](ctf-operacional/index.md) é uma wiki OKF pronta para testar a **F19
Fase 2**: ela pertence ao Workspace e deve aparecer em todos os projetos desse ambiente.

## Instalar no PLEIADES

1. Ative o Workspace que recebeu o bundle `cyber-investigation-full`.
2. Abra **Configurações → Workspaces → Conhecimento do ambiente**.
3. Registre uma wiki com pasta `ctf-operacional` e nome `Operações Cyber — CTF`.
4. No card criado, use **Mostrar na pasta**.
5. Copie o conteúdo da pasta [`ctf-operacional`](ctf-operacional) deste exemplo para a pasta
   aberta, substituindo o `index.md` inicial.

O catálogo é lido dos arquivos a cada turno; as novas páginas passam a ser recuperáveis sem
alterar o projeto. O número de páginas mostrado no card é capturado no registro. Para atualizá-lo,
remova apenas o registro e registre novamente a mesma pasta — os arquivos são preservados.

## Teste rápido

Crie dois projetos no mesmo Workspace e pergunte em ambos:

> Qual é o procedimento quando a extensão de um arquivo diverge dos magic bytes? Responda
> somente com o que estiver na base e cite as fontes.

Depois use o [roteiro completo](ctf-operacional/testes/roteiro-validacao-f19.md).

