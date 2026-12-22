"""Клиент OpenWeatherMap API и агрегация 3-часового прогноза в дневные сводки."""

from __future__ import annotations

import logging
import os
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from statistics import mean
from typing import Any, Optional

import requests
from dotenv import load_dotenv

from geo_locator import Location, detect_location

logger = logging.getLogger(__name__)


class WeatherClientError(Exception):
    """Базовая ошибка клиента OpenWeatherMap."""


class WeatherAuthError(WeatherClientError):
    """Ошибка авторизации (отсутствует или неверный API-ключ, HTTP 401)."""


class WeatherCityNotFoundError(WeatherClientError):
    """Запрошенный город не найден (HTTP 404)."""


class WeatherRateLimitError(WeatherClientError):
    """Превышен лимит запросов к API (HTTP 429)."""


@dataclass(frozen=True)
class DailyForecast:
    """Агрегированный прогноз погоды на один календарный день."""

    city: str
    forecast_date: date
    temp_min: float
    temp_max: float
    humidity: int
    wind_speed: float
    description: str


@dataclass(frozen=True)
class ForecastResult:
    """Результат запроса прогноза: уточнённая локация и список дневных сводок."""

    city: str
    lat: Optional[float]
    lon: Optional[float]
    days: list[DailyForecast]


def _check_api_error(status_code: int, payload: Optional[dict[str, Any]] = None) -> None:
    """Проверяет HTTP-статус и поле 'cod' в ответе OpenWeatherMap."""
    cod = str(payload.get("cod", "")) if isinstance(payload, dict) else ""
    message = payload.get("message", "") if isinstance(payload, dict) else ""

    if status_code == 401 or cod == "401":
        raise WeatherAuthError(
            f"Неверный или неактивированный API-ключ OpenWeatherMap (401): {message}"
        )
    if status_code == 404 or cod == "404":
        raise WeatherCityNotFoundError(
            f"Локация не найдена в OpenWeatherMap (404): {message}"
        )
    if status_code == 429 or cod == "429":
        raise WeatherRateLimitError(
            f"Превышен лимит запросов OpenWeatherMap (429): {message}"
        )
    if status_code >= 400 or (cod and cod != "200"):
        raise WeatherClientError(
            f"Ошибка OpenWeatherMap (HTTP {status_code}, cod={cod}): {message}"
        )


def _pick_day_description(entries: list[tuple[datetime, dict[str, Any]]]) -> str:
    """Выбирает описание погоды: из полуденной точки (~12:00) или самое частое за день."""
    # Ищем точки в интервале 11:00–14:00 и берём ближайшую к 12:00
    midday_candidates = [
        (abs(dt_local.hour - 12), item)
        for dt_local, item in entries
        if 11 <= dt_local.hour <= 14
    ]
    if midday_candidates:
        midday_candidates.sort(key=lambda pair: pair[0])
        weather_list = midday_candidates[0][1].get("weather") or []
        if weather_list and weather_list[0].get("description"):
            desc = str(weather_list[0]["description"]).strip()
            return desc[0].upper() + desc[1:] if desc else "Нет данных"

    # Если полуденной точки нет (например, сегодня уже вечер), берём самое частое описание
    descriptions: list[str] = []
    for _, item in entries:
        weather_list = item.get("weather") or []
        if weather_list and weather_list[0].get("description"):
            descriptions.append(str(weather_list[0]["description"]).strip())

    if not descriptions:
        return "Нет данных"

    most_common = Counter(descriptions).most_common(1)[0][0]
    return most_common[0].upper() + most_common[1:]


def _validate_forecasts(forecasts: list[DailyForecast]) -> None:
    """Базовая валидация агрегированных данных: диапазоны значений и порядок дат."""
    for item in forecasts:
        if not (-90.0 <= item.temp_min <= 65.0 and -90.0 <= item.temp_max <= 65.0):
            raise WeatherClientError(
                f"Подозрительная температура на {item.forecast_date}: "
                f"min={item.temp_min}, max={item.temp_max}"
            )
        if item.temp_min > item.temp_max:
            raise WeatherClientError(
                f"Минимальная температура больше максимальной на {item.forecast_date}"
            )
        if not (0 <= item.humidity <= 100):
            raise WeatherClientError(
                f"Некорректная влажность на {item.forecast_date}: {item.humidity}%"
            )
        if item.wind_speed < 0:
            raise WeatherClientError(
                f"Отрицательная скорость ветра на {item.forecast_date}: {item.wind_speed}"
            )

    for prev_day, curr_day in zip(forecasts, forecasts[1:]):
        if (curr_day.forecast_date - prev_day.forecast_date).days != 1:
            logger.warning(
                "Даты прогноза идут не подряд: %s -> %s",
                prev_day.forecast_date,
                curr_day.forecast_date,
            )


def aggregate_forecast(
    raw_data: dict[str, Any],
    city_name: str,
    num_days: int = 4,
) -> list[DailyForecast]:
    """Группирует 3-часовые точки прогноза в дневные сводки (сегодня + 3 дня)."""
    items = raw_data.get("list")
    if not isinstance(items, list) or not items:
        raise WeatherClientError("Ответ OpenWeatherMap не содержит точек прогноза ('list')")

    city_info = raw_data.get("city") or {}
    tz_offset_sec = int(city_info.get("timezone", 0))
    city_tz = timezone(timedelta(seconds=tz_offset_sec))

    grouped: dict[date, list[tuple[datetime, dict[str, Any]]]] = defaultdict(list)
    for item in items:
        timestamp = item.get("dt")
        if timestamp is None:
            continue
        dt_local = datetime.fromtimestamp(int(timestamp), tz=city_tz)
        grouped[dt_local.date()].append((dt_local, item))

    if not grouped:
        raise WeatherClientError("Не удалось распарсить даты точек прогноза")

    today_local = datetime.now(tz=city_tz).date()
    available_dates = sorted(d for d in grouped if d >= today_local)
    if not available_dates:
        available_dates = sorted(grouped.keys())

    selected_dates = available_dates[:num_days]
    daily_list: list[DailyForecast] = []

    for forecast_day in selected_dates:
        entries = grouped[forecast_day]
        temp_mins = [float(item["main"]["temp_min"]) for _, item in entries]
        temp_maxs = [float(item["main"]["temp_max"]) for _, item in entries]
        humidities = [float(item["main"]["humidity"]) for _, item in entries]
        wind_speeds = [float((item.get("wind") or {}).get("speed", 0.0)) for _, item in entries]

        daily_list.append(
            DailyForecast(
                city=city_name,
                forecast_date=forecast_day,
                temp_min=round(min(temp_mins), 1),
                temp_max=round(max(temp_maxs), 1),
                humidity=round(mean(humidities)),
                wind_speed=round(max(wind_speeds), 1),
                description=_pick_day_description(entries),
            )
        )

    _validate_forecasts(daily_list)
    return daily_list


def fetch_weather_forecast(
    location: Location,
    api_key: Optional[str] = None,
    base_url: Optional[str] = None,
    num_days: int = 4,
    timeout: int = 10,
) -> ForecastResult:
    """Получает прогноз из OpenWeatherMap и возвращает агрегированные данные на 4 дня."""
    key = (api_key or os.getenv("WEATHER_API_KEY") or "").strip()
    if not key or key == "your_openweathermap_api_key_here":
        raise WeatherAuthError(
            "Переменная WEATHER_API_KEY не задана в .env. "
            "Добавь реальный ключ OpenWeatherMap."
        )

    url = (
        base_url
        or os.getenv("WEATHER_API_BASE_URL")
        or "https://api.openweathermap.org/data/2.5/forecast"
    ).strip()

    params: dict[str, Any] = {
        "appid": key,
        "units": "metric",
        "lang": "ru",
    }
    if location.lat is not None and location.lon is not None:
        params["lat"] = location.lat
        params["lon"] = location.lon
        logger.info(
            "Запрос прогноза OpenWeatherMap по координатам (lat=%.4f, lon=%.4f)...",
            location.lat,
            location.lon,
        )
    else:
        params["q"] = location.city
        logger.info("Запрос прогноза OpenWeatherMap по городу '%s'...", location.city)

    try:
        response = requests.get(url, params=params, timeout=timeout)
    except requests.exceptions.Timeout as exc:
        raise WeatherClientError(
            f"Таймаут при обращении к OpenWeatherMap ({timeout} с)"
        ) from exc
    except requests.exceptions.ConnectionError as exc:
        raise WeatherClientError(
            "Ошибка соединения с OpenWeatherMap. Проверь интернет."
        ) from exc
    except requests.exceptions.RequestException as exc:
        raise WeatherClientError(f"Сетевая ошибка OpenWeatherMap: {exc}") from exc

    try:
        payload = response.json()
    except ValueError as exc:
        if response.status_code >= 400:
            _check_api_error(response.status_code, None)
        raise WeatherClientError("OpenWeatherMap вернул некорректный JSON") from exc

    _check_api_error(response.status_code, payload)

    city_info = payload.get("city") or {}
    coord = city_info.get("coord") or {}
    resolved_lat = location.lat if location.lat is not None else coord.get("lat")
    resolved_lon = location.lon if location.lon is not None else coord.get("lon")
    resolved_city = location.city or str(city_info.get("name") or "Unknown")

    daily_forecasts = aggregate_forecast(payload, city_name=resolved_city, num_days=num_days)
    logger.info(
        "Получено %d дневных сводок прогноза для города %s.",
        len(daily_forecasts),
        resolved_city,
    )

    return ForecastResult(
        city=resolved_city,
        lat=float(resolved_lat) if resolved_lat is not None else None,
        lon=float(resolved_lon) if resolved_lon is not None else None,
        days=daily_forecasts,
    )


if __name__ == "__main__":
    # Тестовый запуск: определение города + запрос и агрегация прогноза
    load_dotenv()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    loc = detect_location()
    result = fetch_weather_forecast(loc)
    print(f"\nГород: {result.city} ({result.lat}, {result.lon})")
    for day in result.days:
        print(
            f"  {day.forecast_date} | "
            f"{day.temp_min:+.1f}..{day.temp_max:+.1f} °C | "
            f"{day.description} | влажн. {day.humidity}% | ветер {day.wind_speed} м/с"
        )