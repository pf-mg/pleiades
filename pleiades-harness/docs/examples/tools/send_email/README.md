# send_email — ferramenta de exemplo

Ferramenta de referência para o motor de ferramentas do harness. Envia um e-mail
via SMTP para até 10 destinatários, a partir de um prompt em linguagem natural,
com suporte a imagens embutidas no corpo HTML e a arquivos anexos do workspace.

A descrição em `tool.json` orienta o modelo a escrever o e-mail em **HTML
responsivo e com visual bonito** (estilos inline, largura máxima ~600px,
tipografia e espaçamento cuidados), usando `body` apenas como fallback em texto.

Inspirada no `EmailSender` do projeto Ro-dou, porém reduzida ao essencial: sem
templates e sem dependências externas (usa apenas a biblioteca padrão do Python).

## Configuração

A ferramenta declara sua configuração na seção `config` do `tool.json` e o
harness gera o formulário automaticamente: **Skills & Ferramentas → Ferramentas →
send_email → Configurar**.

| Campo           | Tipo    | Obrigatório | Descrição                                    |
| --------------- | ------- | ----------- | -------------------------------------------- |
| `smtp_host`     | string  | sim         | Servidor SMTP (default `smtp.gmail.com`).    |
| `smtp_port`     | integer | não         | Porta (default 587 = STARTTLS; 465 = SSL).   |
| `smtp_use_ssl`  | boolean | não         | SSL direto em vez de STARTTLS.               |
| `smtp_user`     | string  | sim         | Usuário SMTP (também usado como remetente).  |
| `smtp_password` | secret  | sim         | Senha (para Gmail, [senha de app](https://support.google.com/accounts/answer/185833)). |
| `from_name`     | string  | não         | Nome exibido do remetente.                   |

Os campos comuns chegam ao script via stdin (`payload["config"]`); a senha, por
ser `secret`, fica no cofre local do harness (write-only na UI) e chega apenas
via env `PLEIADES_TOOL_SEND_EMAIL_SMTP_PASSWORD` — nunca em texto plano no
pacote nem em logs. Enquanto os campos obrigatórios não estiverem preenchidos,
a ferramenta não é oferecida ao modelo e o card mostra "requer configuração".

## Instalação no app

1. Abra a view **Skills & Ferramentas**.
2. Entre na aba **Ferramentas**.
3. Clique em **Instalar ferramenta...**.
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
| `attachments` | lista de strings | não         | Caminhos (relativos ao workspace) de anexos convencionais — qualquer formato (máx. 10, 10 MB cada, 25 MB no total). |

### Imagens embutidas

Cada item de `images` aponta para um arquivo de imagem no workspace (`path`) e
define um identificador (`cid`) que o HTML referencia:

```html
<img src="cid:grafico1" alt="Gráfico de vendas" style="max-width:100%;height:auto;">
```

A ferramenta valida que cada `cid` declarado é de fato referenciado no
`body_html` e monta a mensagem como `multipart/related`, de modo que as imagens
aparecem embutidas no corpo, não como anexos.

### Anexos convencionais

Cada item de `attachments` é um caminho de arquivo do workspace (mesma regra das
imagens: caminhos que resolvem fora do workspace são bloqueados). O tipo MIME é
inferido pela extensão (fallback `application/octet-stream`) e a mensagem passa a
ser `multipart/mixed`, com os anexos após o corpo:

> Envie o relatório para fulano@example.com com o assunto "Fechamento" e anexe
> `relatorio.md` e `dados/empresas.csv`.

## Requisitos

- `python3` disponível no `PATH`.
- Acesso de rede ao servidor SMTP configurado.

## Limitações

- Sem CC/BCC ou templates.
- O remetente é sempre o `smtp_user` configurado.
