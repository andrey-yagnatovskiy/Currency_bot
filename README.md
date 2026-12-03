# Currency Bot

Telegram-бот для учёта расходов в поездках. Хранит поездки, остатки и историю расходов в локальной базе SQLite. Для получения курсов использует Exchangerate.host.

## Запуск в Windows

Команды рассчитаны на PowerShell и Python 3.11. Выполняй их в папке проекта. Если рабочее виртуальное окружение уже есть, пропусти его создание и используй его `python.exe`.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Создай `.env` рядом с `travel-wallet-bot.py` и подставь свои значения. Токен бота выдаёт BotFather, ключ валютного API доступен в кабинете Exchangerate.host.

```dotenv
TELEGRAM_BOT_TOKEN=your_telegram_bot_token
CURRENCY_API_KEY=your_exchangerate_host_api_key
```

```powershell
.\.venv\Scripts\python.exe .\travel-wallet-bot.py
```

Открой личный чат с ботом и отправь `/start`. Бот создаст `travel-wallet.sqlite3` при запуске. Чтобы проверить запрос текущих курсов отдельно, запусти `current_api.py` тем же интерпретатором.

## Первая загрузка в пустой репозиторий GitHub

Этот шаг нужен один раз для папки, где ещё нет Git. Если проект уже есть на GitHub, на другом компьютере начни с `git clone https://github.com/andrey-yagnatovskiy/Currency_bot.git`.

1. Создай локальный репозиторий с основной веткой `main` и подготовь файлы к коммиту.

   ```powershell
   git init -b main
   git add -- .gitignore README.md requirements.txt current_api.py travel-wallet-bot.py travel-wallet-storage.py
   git diff --cached --name-only
   ```

   Убедись, что в списке только эти шесть файлов. `.env`, база SQLite и виртуальное окружение хранятся локально.

2. Сохрани первый коммит и отправь ветку `main` на GitHub.

   ```powershell
   git commit -m "Add Currency Bot"
   git remote add origin https://github.com/andrey-yagnatovskiy/Currency_bot.git
   git push -u origin main
   ```

## Как вносить следующие изменения

1. Обнови `main` и создай отдельную ветку для задачи. `update-bot-messages` здесь служит примером имени ветки.

   ```powershell
   git switch main
   git pull --ff-only origin main
   git switch -c update-bot-messages
   ```

2. Внеси изменения, проверь их и сделай коммит. В примере изменён `travel-wallet-bot.py`. Передавай в `git add` имена файлов своей задачи.

   ```powershell
   git status --short
   git diff
   git add -- travel-wallet-bot.py
   git diff --cached
   git commit -m "Update bot messages"
   ```

3. Отправь ветку на GitHub. `-u` связывает её с удалённой веткой, поэтому следующие коммиты из этой ветки можно отправлять командой `git push`.

   ```powershell
   git push -u origin update-bot-messages
   ```

4. Открой репозиторий на GitHub и нажми **Compare & pull request**. Выбери `main` в поле **base** и `update-bot-messages` в поле **compare**. Проверь вкладку **Files changed**, опиши изменения и нажми **Create pull request**. Если внесёшь правки в той же ветке, сделай новый коммит и `git push`. Pull request обновится автоматически.

5. Когда pull request будет принят и слит, обнови локальную `main`.

   ```powershell
   git switch main
   git pull --ff-only origin main
   ```

[Справка GitHub по push](https://docs.github.com/en/get-started/using-git/pushing-commits-to-a-remote-repository) · [Справка GitHub по pull request](https://docs.github.com/en/pull-requests/how-tos/create-pull-requests/creating-a-pull-request)
