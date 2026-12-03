import os
import re
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
from importlib import import_module
from pathlib import Path
from secrets import token_hex

import requests
from babel import Locale
from babel.numbers import get_currency_precision, get_territory_currencies
from telebot import TeleBot
from telebot.types import InlineKeyboardButton, InlineKeyboardMarkup

import current_api


WalletStorage = import_module("travel-wallet-storage").WalletStorage
DATABASE = Path(__file__).with_name("travel-wallet.sqlite3")
PAGE_SIZE = 8
COMMANDS = {
    "start": "menu", "newtrip": "new", "switch": "trips",
    "balance": "balance", "history": "history", "setrate": "rate",
}
BACK = (("В главное меню", "menu"),)
AMOUNT_PATTERN = re.compile(r"[0-9]{1,12}(?:[.,][0-9]{1,12})?")


def keyboard(*rows):
    markup = InlineKeyboardMarkup()
    for row in rows:
        markup.row(*(InlineKeyboardButton(label, callback_data=data) for label, data in row))
    return markup


def normalize_country(value):
    return " ".join(value.casefold().replace("ё", "е").split())


RUSSIAN_TERRITORIES = Locale.parse("ru").territories
COUNTRIES = {
    normalize_country(name): code
    for locale in (Locale.parse("en"), Locale.parse("ru"))
    for code, name in locale.territories.items()
    if len(code) == 2 and code.isalpha()
}
COUNTRIES.update({
    "рф": "RU", "российская федерация": "RU", "сша": "US", "великобритания": "GB",
    "южная корея": "KR", "кндр": "KP", "оаэ": "AE", "чехия": "CZ",
})


def country_currencies(text):
    code = COUNTRIES.get(normalize_country(text), text.strip().upper())
    if len(code) != 2 or code not in RUSSIAN_TERRITORIES:
        raise ValueError("Не нашёл страну. Введи название, например «Китай», или код CN.")
    currencies = get_territory_currencies(code, start_date=date.today())
    if not currencies:
        raise ValueError("Для этой страны нет действующей валюты в справочнике. Выбери другую страну.")
    return RUSSIAN_TERRITORIES[code], currencies


def parse_amount(text):
    cleaned = text.strip().replace(" ", "").replace("\u00a0", "").replace("\u202f", "")
    if not AMOUNT_PATTERN.fullmatch(cleaned):
        raise ValueError("Введи положительное число, например 100 или 100,50.")
    amount = Decimal(cleaned.replace(",", "."))
    if amount <= 0:
        raise ValueError("Сумма или курс должны быть больше нуля.")
    return amount


def currency_amount(amount, currency):
    precision = get_currency_precision(currency)
    with localcontext() as context:
        context.prec = max(context.prec, amount.adjusted() + precision + 2)
        return amount.quantize(Decimal(1).scaleb(-precision), rounding=ROUND_HALF_UP)


def input_money(text, currency):
    amount = parse_amount(text)
    if currency_amount(amount, currency) != amount:
        precision = get_currency_precision(currency)
        raise ValueError(f"{currency} поддерживает до {precision} знаков после запятой.")
    return amount


def display_number(value):
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    whole, _, fraction = text.partition(".")
    grouped = f"{int(whole):,}".replace(",", " ")
    return f"{grouped},{fraction}" if fraction else grouped


def display_rate(rate, home, local):
    return f"1 {local} ≈ {display_number(Decimal(format(rate, '.10g')))} {home}"


def display_balance(trip):
    local = Decimal(trip["balance"])
    home = currency_amount(local * Decimal(trip["rate"]), trip["home_currency"])
    return (
        f"Остаток: {display_number(local)} {trip['local_currency']} = "
        f"{display_number(home)} {trip['home_currency']}"
    )


class ExchangeError(ValueError):
    pass


def fetch_conversion(amount, home, local):
    try:
        data = current_api.convert_currency(str(amount), home, local)
    except requests.RequestException:
        raise ExchangeError("Не удалось получить курс Exchangerate.host. Попробуй ещё раз.") from None
    if not isinstance(data, dict):
        raise ExchangeError("Exchangerate.host вернул неожиданный ответ. Попробуй ещё раз.")
    if data.get("success") is not True:
        error = data.get("error")
        code = error.get("code") if isinstance(error, dict) else None
        message = {
            101: "Exchangerate.host отклонил API-ключ. Проверь настройки бота.",
            104: "Лимит запросов Exchangerate.host исчерпан. Попробуй позже.",
            105: "Тариф Exchangerate.host не разрешает эту конвертацию.",
            401: "Exchangerate.host не поддерживает исходную валюту.",
            402: "Exchangerate.host не поддерживает валюту назначения.",
        }.get(code) if type(code) is int else None
        code_suffix = f" Код {code}." if type(code) is int else ""
        raise ExchangeError(message or f"Сервис не смог конвертировать эту пару.{code_suffix}")
    try:
        result = Decimal(str(data.get("result")))
        if not result.is_finite() or not Decimal("1e-20") <= result <= Decimal("1e20"):
            raise InvalidOperation
        return result
    except (InvalidOperation, ValueError):
        raise ExchangeError("Сервис не вернул корректную сумму конвертации. Попробуй ещё раз.") from None


class TravelBot:
    def __init__(self, bot, storage):
        self.bot = bot
        self.storage = storage
        self.drafts = {}
        bot.message_handler(commands=list(COMMANDS), chat_types=["private"])(self.command)
        bot.message_handler(content_types=["text"], chat_types=["private"])(self.text)
        bot.callback_query_handler(func=lambda call: True)(self.callback)

    def send(self, chat, text, *rows):
        self.bot.send_message(chat, text, reply_markup=keyboard(*rows, BACK))

    def command(self, message):
        command = message.text.split()[0].split("@")[0][1:].lower()
        self.navigate(message.chat.id, message.from_user.id, COMMANDS[command])

    def navigate(self, chat, user, action, parts=()):
        if action != "switch":
            self.drafts.pop(user, None)
        if action == "menu":
            self.bot.send_message(chat, "Кошелёк путешественника. Выбери действие.", reply_markup=keyboard(
                (("Создать новое путешествие", "new"),),
                (("Мои путешествия", "trips"), ("Баланс", "balance")),
                (("История расходов", "history"), ("Изменить курс", "rate")),
            ))
        elif action == "new":
            self.drafts[user] = {"id": token_hex(4), "step": "departure"}
            self.send(chat, "Из какой страны ты выезжаешь? Например, Россия.")
        elif action == "trips":
            self.show_trips(chat, user, int(parts[0]) if parts else 0)
        elif action == "switch":
            trip = self.storage.switch_trip(user, int(parts[0]))
            if trip:
                self.drafts.pop(user, None)
                self.send(chat, f"Активное путешествие: {trip['destination']}\n{display_balance(trip)}")
            else:
                self.send(chat, "Путешествие не найдено.")
        else:
            trip = self.storage.active_trip(user)
            if not trip:
                self.send(chat, "Сначала создай путешествие.", (("Создать новое путешествие", "new"),))
            elif action == "balance":
                self.send(chat, f"{trip['departure']} → {trip['destination']}\n{display_balance(trip)}")
            elif action == "history":
                self.show_history(chat, user, trip, int(parts[0]) if parts else 0)
            elif action == "rate":
                self.drafts[user] = {"id": token_hex(4), "step": "update_rate", "trip_id": trip["id"]}
                rate = display_rate(Decimal(trip["rate"]), trip["home_currency"], trip["local_currency"])
                self.send(chat, f"Текущий курс: {rate}.\nВведи новый курс за 1 {trip['local_currency']} в {trip['home_currency']}.")

    def show_trips(self, chat, user, offset):
        trips = self.storage.list_trips(user, offset, PAGE_SIZE + 1)
        if not trips:
            self.send(chat, "На этой странице путешествий нет.", (("Создать новое путешествие", "new"),))
            return
        active = self.storage.active_trip(user)
        rows = [
            ((f"{'✓ ' if active and active['id'] == trip['id'] else ''}"
              f"{trip['departure']} → {trip['destination']} · №{trip['id']}", f"switch:{trip['id']}"),)
            for trip in trips[:PAGE_SIZE]
        ]
        self.add_pages(rows, "trips", offset, len(trips))
        self.send(chat, "Выбери путешествие.", *rows)

    @staticmethod
    def add_pages(rows, action, offset, count, scope=""):
        previous = (("← Назад", f"{action}:{max(0, offset - PAGE_SIZE)}{scope}"),) if offset else ()
        upcoming = (("Вперёд →", f"{action}:{offset + PAGE_SIZE}{scope}"),) if count > PAGE_SIZE else ()
        if previous or upcoming:
            rows.append(previous + upcoming)

    def show_history(self, chat, user, trip, offset):
        expenses = self.storage.history(user, trip["id"], offset, PAGE_SIZE + 1)
        if not expenses:
            self.send(chat, "В этом путешествии пока нет подтверждённых расходов.")
            return
        lines = [f"История расходов · {trip['destination']} (время UTC)"]
        for item in expenses[:PAGE_SIZE]:
            local = display_number(Decimal(item["local_amount"]))
            home = display_number(Decimal(item["home_amount"]))
            lines.append(f"{item['confirmed_at']} · {local} {trip['local_currency']} = {home} {trip['home_currency']}")
        rows = []
        self.add_pages(rows, "history", offset, len(expenses), f":{trip['id']}")
        self.send(chat, "\n".join(lines), *rows)

    def text(self, message):
        chat, user = message.chat.id, message.from_user.id
        draft = self.drafts.get(user)
        try:
            if draft:
                self.read_draft(chat, user, draft, message.text)
            else:
                self.offer_expense(chat, user, message.text)
        except ValueError as error:
            self.send(chat, str(error))

    def read_draft(self, chat, user, draft, text):
        step = draft["step"]
        if step in ("departure", "destination"):
            name, currencies = country_currencies(text)
            draft[step] = name
            if len(currencies) == 1:
                self.choose_currency(chat, draft, step, currencies[0])
            else:
                draft.update(step=f"pick_{step}", currencies=currencies)
                self.send(chat, f"{name}: выбери валюту.", *(
                    ((currency, f"draft:{draft['id']}:currency:{currency}"),) for currency in currencies
                ))
        elif step == "manual_rate":
            draft.update(rate=parse_amount(text), manual=True)
            self.ask_initial_amount(chat, draft)
        elif step == "initial_amount":
            self.preview_trip(chat, draft, input_money(text, draft["home"]))
        elif step == "update_rate":
            rate = parse_amount(text)
            if not self.storage.update_rate(user, draft["trip_id"], rate):
                raise ValueError("Активное путешествие изменилось. Открой раздел «Изменить курс» ещё раз.")
            self.drafts.pop(user, None)
            self.send(chat, f"Курс обновлён.\n{display_balance(self.storage.active_trip(user))}")
        else:
            self.send(chat, "Выбери вариант кнопками под предыдущим сообщением.")

    def choose_currency(self, chat, draft, side, currency):
        if side == "departure":
            draft.update(home=currency, step="destination")
            self.send(chat, "В какую страну едешь? Например, Китай.")
            return
        draft.update(local=currency, step="destination")
        result = fetch_conversion(Decimal(1), draft["home"], currency)
        draft.update(rate=Decimal(1) / result, step="accept_rate")
        prefix = f"draft:{draft['id']}"
        rate = display_rate(draft["rate"], draft["home"], currency)
        self.send(chat, f"Курс Exchangerate.host: {rate}. Подходит?", (
            ("✅ Да", f"{prefix}:market"), ("❌ Нет, введу свой", f"{prefix}:manual"),
        ))

    def ask_initial_amount(self, chat, draft):
        draft["step"] = "initial_amount"
        self.send(chat, f"Введи стартовую сумму в {draft['home']}.")

    def preview_trip(self, chat, draft, amount):
        rate = draft["rate"]
        if draft["manual"]:
            converted = amount / rate
        else:
            converted = fetch_conversion(amount, draft["home"], draft["local"])
            rate = amount / converted
        balance = currency_amount(converted, draft["local"])
        if balance <= 0:
            raise ValueError(f"После округления баланс равен нулю. Введи большую сумму в {draft['home']}.")
        draft.update(step="confirm_trip", rate=rate, balance=balance)
        self.send(
            chat,
            f"{draft['departure']} → {draft['destination']}\n"
            f"Старт: {display_number(amount)} {draft['home']} ≈ {display_number(balance)} {draft['local']}\n"
            f"Курс: {display_rate(rate, draft['home'], draft['local'])}. Создать путешествие?",
            (("✅ Создать", f"draft:{draft['id']}:save"), ("❌ Отмена", "menu")),
        )

    def handle_draft_choice(self, chat, user, draft_id, action, value=None):
        draft = self.drafts.get(user)
        if draft is None or draft["id"] != draft_id:
            self.send(chat, "Этот шаг уже закрыт. Продолжи через главное меню.")
            return
        step = draft["step"]
        if action == "currency" and step in ("pick_departure", "pick_destination") and value in draft["currencies"]:
            self.choose_currency(chat, draft, step.removeprefix("pick_"), value)
        elif action == "market" and step == "accept_rate":
            draft["manual"] = False
            self.ask_initial_amount(chat, draft)
        elif action == "manual" and step == "accept_rate":
            draft["step"] = "manual_rate"
            self.send(chat, f"Сколько {draft['home']} стоит 1 {draft['local']}? Введи число.")
        elif action == "save" and step == "confirm_trip":
            self.storage.create_trip(
                user, draft["departure"], draft["destination"],
                draft["home"], draft["local"], draft["rate"], draft["balance"],
            )
            self.drafts.pop(user, None)
            self.send(chat, f"Путешествие создано.\n{display_balance(self.storage.active_trip(user))}")
        else:
            self.send(chat, "Этот шаг уже закрыт. Используй кнопки последнего сообщения.")

    def offer_expense(self, chat, user, text):
        trip = self.storage.active_trip(user)
        if trip is None:
            self.send(chat, "Сначала создай путешествие.", (("Создать новое путешествие", "new"),))
            return
        local = input_money(text, trip["local_currency"])
        home = currency_amount(local * Decimal(trip["rate"]), trip["home_currency"])
        if local > Decimal(trip["balance"]):
            self.send(chat, f"На эту трату не хватает средств.\n{display_balance(trip)}")
            return
        request = self.storage.propose_expense(trip, local, home)
        self.send(
            chat,
            f"{display_number(local)} {trip['local_currency']} = {display_number(home)} {trip['home_currency']}\n"
            "Учесть как расход?",
            (("✅ Да", f"expense:{request}:yes"), ("❌ Нет", f"expense:{request}:no")),
        )

    def handle_expense_choice(self, chat, user, expense_id, choice):
        status = self.storage.decide_expense(user, expense_id, choice == "yes")
        texts = {
            "missing": "Расход не найден.",
            "processed": "Этот расход уже обработан.",
            "rejected": "Расход не учтён.",
            "stale": "Курс или активное путешествие изменились. Введи сумму заново.",
            "insufficient": "На эту трату больше не хватает средств.",
        }
        if status == "confirmed":
            self.send(chat, f"Расход учтён.\n{display_balance(self.storage.active_trip(user))}")
        else:
            self.send(chat, texts[status])

    def callback(self, call):
        if not call.message or call.message.chat.type != "private":
            self.bot.answer_callback_query(call.id, "Открой личный чат с ботом.")
            return
        self.bot.answer_callback_query(call.id)
        chat, user = call.message.chat.id, call.from_user.id
        action, *parts = (call.data or "").split(":")
        try:
            if action == "draft" and len(parts) in (2, 3):
                self.handle_draft_choice(chat, user, *parts)
            elif action == "expense" and len(parts) == 2 and parts[0].isdigit() and parts[1] in ("yes", "no"):
                self.handle_expense_choice(chat, user, int(parts[0]), parts[1])
            elif action in ("menu", "new", "balance", "rate") and not parts:
                self.navigate(chat, user, action)
            elif action in ("trips", "history") and not parts:
                self.navigate(chat, user, action)
            elif action in ("trips", "switch") and len(parts) == 1 and parts[0].isdigit():
                self.navigate(chat, user, action, parts)
            elif action == "history" and len(parts) == 2 and all(part.isdigit() for part in parts):
                trip = self.storage.active_trip(user)
                if trip and trip["id"] == int(parts[1]):
                    self.navigate(chat, user, action, parts)
                else:
                    self.send(chat, "Активное путешествие изменилось. Открой историю заново.")
        except ValueError as error:
            self.send(chat, str(error))


def main():
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit("Добавь TELEGRAM_BOT_TOKEN в файл .env.")
    if not current_api.API_KEY:
        raise SystemExit("Добавь CURRENCY_API_KEY в файл .env.")
    try:
        bot = TeleBot(token, threaded=False)
    except ValueError:
        raise SystemExit("Проверь формат TELEGRAM_BOT_TOKEN в файле .env.") from None
    app = TravelBot(bot, WalletStorage(DATABASE))
    app.bot.infinity_polling(allowed_updates=["message", "callback_query"])


if __name__ == "__main__":
    main()
