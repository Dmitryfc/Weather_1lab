"""Модуль автоматического определения местоположения через IP Geolocation API."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Any, Optional

import requests
from dotenv import load_dotenv

logger = logging.getLogger(__name__)


class GeoLocationError(Exception):
    """Исключение, возникающее при невозможности определить местоположение."""


@dataclass(frozen=True)
class Location:
    """Данные о местоположении пользователя."""

    city: str
    lat: Optional[float] = None
    lon: Optional[float] = None
    country: Optional[str] = None
    source: str = "ip_api"  # "ip_api" или "fallback"


def _parse_coordinates(data: dict[str, Any]) -> tuple[float, float]:
    """Извлекает широту и долготу из ответа разных IP Geolocation API."""
    # Формат ipinfo.io: "loc": "55.7558,37.6176"
    if "loc" in data and isinstance(data["loc"], str):
        parts = [part.strip() for part in data["loc"].split(",")]
        if len(parts) == 2:
            lat, lon = float(parts[0]), float(parts[1])
            return lat, lon
        raise ValueError(f"Некорректный формат поля 'loc': {data['loc']!r}")

    # Форматы ipapi.co / freeipapi.com (latitude, longitude) и ip-api.com (lat, lon)
    raw_lat = data.get("latitude", data.get("lat"))
    raw_lon = data.get("longitude", data.get("lon"))
    if raw_lat is not None and raw_lon is not None:
        return float(raw_lat), float(raw_lon)

    raise ValueError("В ответе гео-API отсутствуют координаты")


def _parse_geo_response(data: Any) -> Location:
    """Валидирует JSON-ответ гео-API и преобразует его в объект Location."""
    if not isinstance(data, dict):
        raise ValueError("Ответ гео-API не является JSON-объектом")

    # Проверка явных ошибок в теле ответа (ip-api.com, ipapi.co и др.)
    if data.get("status") == "fail" or data.get("error"):
        reason = data.get("message") or data.get("reason") or data.get("error")
        raise ValueError(f"Гео-API вернул ошибку: {reason}")

    city = data.get("city") or data.get("cityName")
    if not city or not isinstance(city, str) or not city.strip():
        raise ValueError("В ответе гео-API отсутствует название города")

    lat, lon = _parse_coordinates(data)
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        raise ValueError(f"Координаты вне допустимого диапазона: lat={lat}, lon={lon}")

    country = data.get("country") or data.get("country_name") or data.get("countryCode")
    return Location(
        city=city.strip(),
        lat=lat,
        lon=lon,
        country=str(country).strip() if country else None,
        source="ip_api",
    )


def _use_fallback(fallback_city: Optional[str], reason: str) -> Location:
    """Возвращает резервный город из переменных окружения при сбое гео-API."""
    if fallback_city and fallback_city.strip():
        logger.warning(
            "Не удалось определить локацию автоматически (%s). "
            "Используем резервный город из GEO_API_FALLBACK_CITY: %s",
            reason,
            fallback_city.strip(),
        )
        return Location(
            city=fallback_city.strip(),
            lat=None,
            lon=None,
            country=None,
            source="fallback",
        )

    raise GeoLocationError(
        f"Не удалось определить местоположение ({reason}), "
        "а резервная переменная GEO_API_FALLBACK_CITY не задана."
    )


def detect_location(
    geo_api_url: Optional[str] = None,
    fallback_city: Optional[str] = None,
    timeout: int = 10,
) -> Location:
    """Определяет город и координаты через IP Geolocation API с fallback на .env."""
    url = (geo_api_url or os.getenv("GEO_API_URL") or "https://ipinfo.io/json").strip()
    fallback = (
        fallback_city
        if fallback_city is not None
        else os.getenv("GEO_API_FALLBACK_CITY")
    )

    logger.info("Определение местоположения через %s ...", url)

    try:
        response = requests.get(
            url,
            timeout=timeout,
            headers={"User-Agent": "weather-etl-lab/1.0"},
        )

        if response.status_code == 429:
            return _use_fallback(fallback, "превышен лимит запросов к гео-API (HTTP 429)")

        response.raise_for_status()
        data = response.json()
        location = _parse_geo_response(data)

        logger.info(
            "Местоположение определено: %s (lat=%.4f, lon=%.4f)",
            location.city,
            location.lat,
            location.lon,
        )
        return location

    except requests.exceptions.Timeout:
        return _use_fallback(fallback, f"таймаут запроса ({timeout} с)")
    except requests.exceptions.ConnectionError:
        return _use_fallback(fallback, "нет подключения к гео-API")
    except requests.exceptions.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else "unknown"
        return _use_fallback(fallback, f"HTTP-ошибка {status}")
    except requests.exceptions.RequestException as exc:
        return _use_fallback(fallback, f"сетевая ошибка: {exc}")
    except (ValueError, KeyError, TypeError) as exc:
        return _use_fallback(fallback, f"некорректный ответ гео-API: {exc}")


if __name__ == "__main__":
    # Тестовый запуск модуля отдельно
    load_dotenv()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    loc = detect_location()
    print(f"Результат: {loc}")