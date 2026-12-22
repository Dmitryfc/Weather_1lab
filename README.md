# Weather ETL — прогноз погоды на Python

Учебный ETL-проект на Python: автоматически определяет местоположение пользователя по IP, получает прогноз погоды на сегодня и ближайшие 3 дня из OpenWeatherMap, агрегирует 3-часовые интервалы в дневные сводки, сохраняет их в локальную БД SQLite через SQLAlchemy и выгружает красивый отчёт в формате Markdown.

## Используемые технологии и API

- **Python 3.10+**
- **requests** — HTTP-запросы к внешним API
- **SQLAlchemy 2.x** — ORM-модели и работа с SQLite
- **python-dotenv** — загрузка конфигурации из `.env`
- **IP Geolocation API** (`ipinfo.io` / `ipapi.co` / `ip-api.com`) — определение города и координат по IP (с резервным городом из `.env`)
- **OpenWeatherMap API** (`5 Day / 3 Hour Forecast`) — данные прогноза погоды

## Структура проекта

```text
weather-etl-lab/
├── .gitignore          # Исключает .env, БД, отчёт, .venv и кэш Python
├── .env.example        # Шаблон переменных окружения без реальных ключей
├── README.md           # Документация и инструкция по запуску
├── requirements.txt    # Зависимости проекта
├── main.py             # Точка входа: запускает весь ETL-пайплайн и выводит отчёт
├── geo_locator.py      # Автоопределение города и координат через IP Geolocation API
├── weather_client.py   # Запрос к OpenWeatherMap, агрегация в дневные сводки и валидация
├── db_models.py        # ORM-модель weather_forecast, инициализация БД и защита от дубликатов
└── exporter.py         # Выгрузка данных из SQLite в форматированный Markdown-файл
```

> Файлы `.env`, `weather_lab.db` и `weather_report.md` создаются локально при настройке/запуске и не попадают в репозиторий.

## Установка

1. Клонируйте репозиторий и перейдите в папку проекта:

```bash
git clone <URL_вашего_репозитория>
cd <папка_проекта>
```

2. Создайте и активируйте виртуальное окружение:

```powershell
# Windows (PowerShell)
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

```bash
# Linux / macOS
python3 -m venv .venv
source .venv/bin/activate
```

3. Установите зависимости:

```bash
pip install -r requirements.txt
```

## Настройка

1. Зарегистрируйтесь на [openweathermap.org](https://openweathermap.org/api), подтвердите почту и получите бесплатный API-ключ в разделе **My API keys**.
2. Скопируйте файл `.env.example` в `.env`:

```powershell
copy .env.example .env
```

3. Откройте `.env` и заполните свои параметры (пример без реальных ключей):

```dotenv
WEATHER_API_KEY=your_openweathermap_api_key_here
WEATHER_API_BASE_URL=https://api.openweathermap.org/data/2.5/forecast

GEO_API_URL=https://ipinfo.io/json
GEO_API_FALLBACK_CITY=Moscow

DB_URL=sqlite:///weather_lab.db
DB_USER=weather_user
DB_PASSWORD=change_me_password

ENVIRONMENT=development
OUTPUT_FILE=weather_report.md
```

## Запуск

Полный цикл (определение локации → OpenWeatherMap → SQLite → Markdown):

```bash
python main.py
```

Дополнительные параметры CLI:

```bash
# Запросить прогноз для конкретного города вручную
python main.py --city "Moscow"

# Только перегенерировать Markdown-отчёт из уже сохранённой БД (без запроса к API)
python main.py --export-only
```

## Пример ожидаемого вывода

### Консольный отчёт

```text
============================================================
ИТОГОВЫЙ ОТЧЁТ WEATHER ETL
============================================================
Город:              Kirov (IP Geolocation API)
Координаты:         58.5981, 49.6578
Даты прогноза:      2026-12-22, 2026-12-23, 2026-12-24, 2026-12-25
Сохранено в БД:     4 новых (пропущено дубликатов: 0)
Выходной файл:      C:\...\weather_report.md
============================================================
```

### Фрагмент `weather_report.md`

```markdown
# Прогноз погоды

Отчёт сформирован автоматически на основе данных OpenWeatherMap, сохранённых в локальной БД SQLite.

**Автоматически определённая локация:** Kirov (`58.5981, 49.6578`)  
**Период:** 2026-12-22 – 2026-12-25

| Дата       | Мин. темп. (°C) | Макс. темп. (°C) | Описание              | Влажность (%) | Ветер (м/с) |
|------------|-----------------|------------------|-----------------------|---------------|-------------|
| 2026-12-22 | -8.5            | -3               | Небольшой снег        | 82            | 4.1         |
| 2026-12-23 | -10             | -5.2             | Переменная облачность | 78            | 3           |
| 2026-12-24 | -11.4           | -6               | Пасмурно              | 85            | 2.8         |
| 2026-12-25 | -9              | -4.5             | Облачно               | 80            | 3.4         |
```