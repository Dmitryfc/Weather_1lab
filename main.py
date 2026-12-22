"""Точка входа ETL-контура: геолокация -> OpenWeatherMap -> SQLite -> Markdown."""

from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import date

from dotenv import load_dotenv

from db_models import DatabaseError, get_city_forecasts, init_db, save_forecasts
from exporter import ExportError, export_to_markdown
from geo_locator import GeoLocationError, Location, detect_location
from weather_client import WeatherClientError, fetch_weather_forecast

logger = logging.getLogger("weather_etl")


def configure_logging() -> None:
    """Настраивает логирование с учётом переменной ENVIRONMENT из .env."""
    env = os.getenv("ENVIRONMENT", "development").strip().lower()
    level = logging.DEBUG if env == "debug" else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )


def parse_args() -> argparse.Namespace:
    """Разбирает необязательные аргументы командной строки."""
    parser = argparse.ArgumentParser(
        description="Weather ETL: прогноз погоды OpenWeatherMap -> SQLite -> Markdown"
    )
    parser.add_argument(
        "--city",
        type=str,
        default=None,
        help="Указать город вручную вместо автоопределения по IP",
    )
    parser.add_argument(
        "--export-only",
        action="store_true",
        help="Не обращаться к API, а выгрузить отчёт из уже сохранённых данных БД",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=4,
        help="Количество дней прогноза (по умолчанию 4: сегодня + 3)",
    )
    return parser.parse_args()


def print_console_report(
    city: str,
    lat: float | None,
    lon: float | None,
    location_source: str,
    dates: list[date],
    inserted: int,
    skipped: int,
    output_path: str,
) -> None:
    """Выводит итоговый отчёт о выполнении пайплайна в консоль."""
    coords_str = f"{lat:.4f}, {lon:.4f}" if lat is not None and lon is not None else "не определены"
    source_str = "IP Geolocation API" if location_source == "ip_api" else "ручной ввод / fallback (.env)"
    dates_str = ", ".join(d.isoformat() for d in dates) if dates else "нет"

    print("\n" + "=" * 60)
    print("ИТОГОВЫЙ ОТЧЁТ WEATHER ETL")
    print("=" * 60)
    print(f"Город:              {city} ({source_str})")
    print(f"Координаты:         {coords_str}")
    print(f"Даты прогноза:      {dates_str}")
    print(f"Сохранено в БД:     {inserted} новых (пропущено дубликатов: {skipped})")
    print(f"Выходной файл:      {output_path}")
    print("=" * 60 + "\n")


def run_pipeline() -> int:
    """Выполняет полный ETL-цикл и возвращает код завершения процесса."""
    load_dotenv()
    configure_logging()
    args = parse_args()

    try:
        # 1. Инициализация базы данных SQLite
        _, session_factory = init_db()

        # 2. Определение местоположения
        if args.city:
            location = Location(city=args.city.strip(), source="manual")
            logger.info("Город задан вручную через --city: %s", location.city)
        else:
            location = detect_location()

        inserted = 0
        skipped = 0
        city_name = location.city
        lat = location.lat
        lon = location.lon

        # 3. Запрос прогноза и сохранение в БД (если не указан --export-only)
        if not args.export_only:
            forecast = fetch_weather_forecast(location, num_days=args.days)
            city_name = forecast.city
            lat = forecast.lat
            lon = forecast.lon

            stats = save_forecasts(session_factory, forecast.days)
            inserted = stats.inserted
            skipped = stats.skipped
            from_date = forecast.days[0].forecast_date if forecast.days else date.today()
        else:
            logger.info("Режим --export-only: пропускаем запрос к OpenWeatherMap.")
            from_date = date.today()

        # 4. Чтение актуальных записей из БД и экспорт в Markdown
        db_records = get_city_forecasts(
            session_factory,
            city=city_name,
            from_date=from_date,
            limit=args.days,
        )
        if not db_records and args.export_only:
            # Если на сегодня записей нет, пробуем взять любые последние по этому городу
            db_records = get_city_forecasts(session_factory, city=city_name, limit=args.days)

        output_path = export_to_markdown(
            records=db_records,
            city=city_name,
            lat=lat,
            lon=lon,
            location_source=location.source,
        )

        # 5. Вывод краткого отчёта в консоль
        print_console_report(
            city=city_name,
            lat=lat,
            lon=lon,
            location_source=location.source,
            dates=[rec.forecast_date for rec in db_records],
            inserted=inserted,
            skipped=skipped,
            output_path=str(output_path),
        )
        return 0

    except (GeoLocationError, WeatherClientError, DatabaseError, ExportError) as exc:
        logger.error("Выполнение прервано: %s", exc)
        print(f"\n[ОШИБКА] {exc}\n", file=sys.stderr)
        return 1
    except Exception as exc:
        logger.exception("Непредвиденная ошибка при выполнении пайплайна")
        print(f"\n[НЕПРЕДВИДЕННАЯ ОШИБКА] {exc}\n", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(run_pipeline())