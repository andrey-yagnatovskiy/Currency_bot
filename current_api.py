from decimal import Decimal
from dotenv import load_dotenv
import os
import requests

load_dotenv()

API_KEY = os.getenv("CURRENCY_API_KEY")

def get_current_rate(default: str = "USD", currencies: list[str] = ["EUR", "GBP", "JPY"]) :
    url = "https://api.exchangerate.host/live"
    params = {
        "access_key": API_KEY,
        "source": default,
        "currencies": ",".join(currencies)
        # ",".join(currencies) означает объединение в строку с разделителем-запятой
    }

    response = requests.get(url, params=params, timeout=(5, 10))
    data = response. json()
    return data

def convert_currency(amount, from_currency, to_currency):
    url = "https://api.exchangerate.host/convert"
    params = {
        "access_key": API_KEY,
        "from": from_currency,
        "to": to_currency,
        "amount": amount
    }

    response = requests.get(url, params=params, timeout=(5, 10), allow_redirects=False)
    data = response.json(parse_float=Decimal)
    if not response.ok and (not isinstance(data, dict) or data.get("success") is not False):
        response.raise_for_status()
    return data

if __name__ == "__main__":
    try:
        data = get_current_rate(default="RUB", currencies=["USD", "EUR", "GBP", "JPY", "CNY"])
    except requests.exceptions.Timeout:
        raise SystemExit("Превышено время ожидания ответа от Exchangerate.host.") from None
    except requests.exceptions.ConnectionError:
        raise SystemExit("Не удалось подключиться к Exchangerate.host.") from None
    if not isinstance(data, dict):
        raise SystemExit("Exchangerate.host вернул неожиданный формат ответа.")
    if data.get("success") is not True:
        error = data.get("error")
        if isinstance(error, dict) and type(error.get("code")) is int:
            raise SystemExit(f"Exchangerate.host вернул ошибку с кодом {error['code']}.")
        raise SystemExit("Exchangerate.host вернул ошибку без кода.")

    quotes = data.get("quotes")
    if not isinstance(quotes, dict):
        raise SystemExit("В успешном ответе Exchangerate.host отсутствуют курсы валют.")
    print(quotes)
