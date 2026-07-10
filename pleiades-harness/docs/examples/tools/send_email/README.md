# send_email — ferramenta de exemplo

Ferramenta de referência para o motor de ferramentas do harness. Envia um e-mail
via SMTP para até 10 destinatários, a partir de um prompt em linguagem natural,
com suporte a imagens embutidas no corpo HTML.

A descrição em `tool.json` orienta o modelo a escrever o e-mail em **HTML
responsivo e com visual bonito** (estilos inline, largura máxima ~600px,
tipografia e espaçamento cuidados), usando `body` apenas como fallback em texto.

Inspirada no `EmailSender` do projeto Ro-dou, porém reduzida ao essencial: sem
templates, sem anexos e sem dependências externas (usa apenas `smtplib` da
biblioteca padrão do Python).

## Configuração

Por enquanto não há mecanismo de configuração no harness, então os dados do
servidor SMTP ficam **hardcoded** nas constantes no topo de `run.py`:

```python
SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 587
SMTP_USE_SSL = False
SMTP_USER = "seu-usuario@gmail.com"
SMTP_PASSWORD = "sua-senha-de-app"
FROM_NAME = "Pleiades Harness"
FROM_EMAIL = SMTP_USER
```

Edite esses valores antes de instalar o pacote. Para Gmail, gere uma
[senha de app](https://support.google.com/accounts/answer/185833).

> ⚠️ **Atenção:** a senha fica em texto plano dentro do pacote da ferramenta.
> Este é um exemplo didático — futuramente a ideia é mover essas credenciais
> para um cofre de variáveis globais do pleiades-harness.

## Instalação no app

1. Abra a view **Skills & Ferramentas**.
2. Entre na aba **Ferramentas**.
3. Clique em **Instalar pacote...**.
4. Selecione a pasta `send_email`.

## Exemplo de uso

Pergunte ao assistente:

> Envie um e-mail para fulano@example.com com o assunto "Relatório semanal"
> resumindo os pontos que discutimos acima.

## Parâmetros

| Parâmetro   | Tipo               | Obrigatório | Descrição                                  |
| ----------- | ------------------ | ----------- | ------------------------------------------ |
| `to`        | lista de strings   | sim         | Destinatários (máx. 10).                   |
| `subject`   | string             | sim         | Assunto do e-mail.                         |
| `body`      | string             | sim         | Corpo em texto simples (fallback).         |
| `body_html` | string             | não         | Corpo em HTML responsivo e bem cuidado.    |
| `images`    | lista de objetos   | não         | Imagens embutidas: `{path, cid}` (máx. 10, 5 MB cada; png/jpg/gif/webp). |

### Imagens embutidas

Cada item de `images` aponta para um arquivo de imagem no workspace (`path`) e
define um identificador (`cid`) que o HTML referencia:

```html
<img src="cid:grafico1" alt="Gráfico de vendas" style="max-width:100%;height:auto;">
```

A ferramenta valida que cada `cid` declarado é de fato referenciado no
`body_html` e monta a mensagem como `multipart/related`, de modo que as imagens
aparecem embutidas no corpo, não como anexos.

## Requisitos

- `python3` disponível no `PATH`.
- Acesso de rede ao servidor SMTP configurado.

## Limitações

- Credenciais hardcoded (ver seção Configuração).
- Sem anexos convencionais, CC/BCC ou templates (imagens só como embutidas no HTML).
- O remetente é sempre o definido em `FROM_EMAIL`.
