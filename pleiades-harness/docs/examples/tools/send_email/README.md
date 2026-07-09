# send_email — ferramenta de exemplo

Ferramenta de referência para o motor de ferramentas do harness. Envia um e-mail
simples (texto e opcionalmente HTML) via SMTP para até 10 destinatários, a partir
de um prompt em linguagem natural.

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
| `body`      | string             | sim         | Corpo em texto simples.                    |
| `body_html` | string             | não         | Corpo alternativo em HTML.                 |

## Requisitos

- `python3` disponível no `PATH`.
- Acesso de rede ao servidor SMTP configurado.

## Limitações

- Credenciais hardcoded (ver seção Configuração).
- Sem anexos, CC/BCC ou templates.
- O remetente é sempre o definido em `FROM_EMAIL`.
