"""Hard-coded service content (first iteration, no database).

Limits imposed by the cartridge (protocol doc §6.3):
- Outros (group 4): at most 4 items, with fixed roles; item 4 is the purchase-order form.
- other groups: at most 40 items;
- received mail: at most 4 per connection;
- Outros + mail + one group share a 25000-byte buffer.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

DOMAIN = "meganet.tectoy.com.br"

# Special mailboxes the cartridge addresses on its own.
SPECIAL_ADDRESSES = {
    "sugestoes": "Sugestões Tec Toy",
    "abril": "Editora Abril",
    "shopping": "Pedidos de compra",
}

# Names that already exist, to exercise the cadastro refusal path.
EXISTING_USERS = {"tectoy", "sega", "admin"}

# A user name that the server always refuses on #id, to exercise the error screen.
REFUSED_USER = "erro"

LOGIN_USER = b"meganet"
LOGIN_PASSWORD = b"guerta"


@dataclass
class Mail:
    sender: str
    to: str
    subject: str
    body: str
    date: datetime = field(default_factory=datetime.now)

    def render(self) -> str:
        return (
            f"De: {self.sender}\n"
            f"Data: {self.date:%d/%m/%Y %H:%M}\n"
            f"Assunto: {self.subject}\n"
            f"\n{self.body}"
        )


def welcome_mails(user: str) -> list[Mail]:
    return [
        Mail(
            sender="Tec Toy",
            to=user,
            subject="Bem-vindo ao MEGA NET!",
            body=(
                f"Olá, {user}!\n\n"
                "Este é o servidor de testes do MEGA NET. Tudo o que você vê aqui "
                "ainda é conteúdo fixo, mas as mensagens que você enviar para outro "
                "usuário chegam na caixa dele enquanto o servidor estiver no ar.\n\n"
                "Divirta-se!\nEquipe MEGA NET"
            ),
        ),
        Mail(
            sender="Sega Club",
            to=user,
            subject="Dica da semana",
            body=(
                "Esta é uma mensagem de teste com acentuação: ação, café, você, "
                "pão, avô, ÀÉÍÓÚ. Se tudo aparecer certo, o leitor está ok."
            ),
        ),
    ]


def id_message(user: str) -> str:
    if user.lower() == REFUSED_USER:
        return "ERRO: usuário ou senha inválidos.\nVerifique seus dados e tente novamente."
    now = datetime.now()
    return (
        f"Olá, {user}!\n"
        f"Conexão em {now:%d/%m/%Y} às {now:%H:%M}.\n"
        "Bem-vindo ao MEGA NET."
    )


def senha_message(user: str, old: str, new: str) -> str:
    if user.lower() == REFUSED_USER:
        return "ERRO: senha antiga não confere."
    return f"Senha de {user} alterada com sucesso."


GROUPS: dict[str, list[str]] = {
    # 1 - Tec Toy News: Tec Toy News, Dicas, Sega Club (help text $3CAC5)
    "1": [
        "TEC TOY NEWS\n\nItem de teste: promoções, produtos e lançamentos "
        "da Tec Toy.",
        "DICAS\n\nItem de teste do grupo Tec Toy News. Aqui entram as dicas "
        "de todos os consoles.",
        "SEGA CLUB\n\nO que é: o clube oficial dos fãs Sega no Brasil.\n"
        "Para ficar sócio: mande uma mensagem para sugestoes@" + DOMAIN
        + " com o seu nome no MEGA NET.",
    ],
    # 2 - Internet: news from the Internet and the Lista Mega Net ($3CBB4)
    "2": [
        "INTERNET\n\nA rede mundial de computadores chega ao Brasil. "
        "Com o MEGA NET você troca mensagens com qualquer pessoa que tenha "
        "um endereço eletrônico.",
        "LISTA MEGA NET\n\n"
        "paulo - Sonic, RPG\n"
        "tectoy - suporte\n"
        "sega - Sega Club\n\n"
        "Mande uma mensagem e faça novos amigos!",
    ],
    # 3 - Revista: the Abril electronic magazine ($3D07E)
    "3": [
        "REVISTA ELETRÔNICA\n\nEdição de teste. Este item ocupa o lugar "
        "das matérias da revista.",
        "SEGUNDA MATÉRIA\n\nTexto de teste para conferir a rolagem: "
        + " ".join("linha %d." % i for i in range(1, 31)),
    ],
    # 4 - Outros: 4 fixed slots; slot 4 is the purchase-order form template ($681C)
    "4": [
        "NOVIDADES\n\nServidor de testes do MEGA NET no ar. Envie uma "
        "mensagem para você mesmo para testar o correio.",
        "PROMOÇÕES\n\nItem de teste do grupo Outros (posição 2).",
        "AJUDA\n\nPara ler suas mensagens entre na opção RECEBER quando houver "
        "um ícone de carta na tela.",
        "PEDIDO DE COMPRA\n"
        "Produto:\n"
        "Quantidade:\n"
        "Nome:\n"
        "Telefone:\n",
    ],
}


def news_items(group: str) -> list[str]:
    items = GROUPS.get(group, [])
    limit = 4 if group == "4" else 40
    assert len(items) <= limit, f"group {group} has more than {limit} items"
    return items or [""]
