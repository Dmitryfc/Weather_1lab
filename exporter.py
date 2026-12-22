"""Экспорт прогноза погоды из базы данных в файл формата Markdown."""

from __future__ import annotations

import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Optional, Sequence

from db_models import WeatherForecast

logger = logging.getLogger(__name__)


class ExportError(Exception):
    """Ошибка при формировании или записи Markdown-отчёта."""


def _format_number(value: float) -> str:
    """Форматирует число: убирает лишний '.0', сохраняя десятичную часть при наличии."""
    rounded = round(float(value), 1)
    if rounded.is_integer():
        return str(int(rounded))
    return f"{rounded:.1f}"


def _build_markdown_table(headers: list[str], rows: list[list[str]]) -> str:
    """Собирает аккуратно выровненную Markdown-таблицу."""
    col_widths = [len(h) for h in headers]
    for row in rows:
        for idx, cell in enumerate(row):
            col_widths[idx] = max(col_widths[idx], len(cell))

    def format_row(cells: list[str]) -> str:
        padded = [cell.ljust(col_widths[idx]) for idx, cell in enumerate(cells)]
        return "| " + " | ".join(padded) + " |"

    separator = "|-" + "-|-".join("-" * w for w in col_widths) + "-|"
    lines = [format_row(headers), separator]
    lines.extend(format_row(row) for row in rows)
    return "\n".join(lines)


def render_markdown_report(
    records: Sequence[WeatherForecast],
    city: str,
    lat: Optional[float] = None,
    lon: Optional[float] = None,
    location_source: str = "ip_api",
) -> str:
    """Формирует текст Markdown-отчёта по списку записей из БД."""
    if not records:
        raise ExportError(f"Нет данных в БД для формирования отчёта по городу '{city}'.")

    sorted_records = sorted(records, key=lambda rec: rec.forecast_date)
    start_date = sorted_records[0].forecast_date.isoformat()
    end_date = sorted_records[-1].forecast_date.isoformat()

    location_label = (
        "Автоматически определённая локация"
        if location_source == "ip_api"
        else "Локация (из резервной конфигурации .env)"
    )
    coords_suffix = (
        f" (`{lat:.4f}, {lon:.4f}`)"
        if lat is not None and lon is not None
        else ""
    )

    headers = [
        "Дата",
        "Мин. темп. (°C)",
        "Макс. темп. (°C)",
        "Описание",
        "Влажность (%)",
        "Ветер (м/с)",
    ]
    rows = [
        [
            rec.forecast_date.isoformat(),
            _format_number(rec.temp_min),
            _format_number(rec.temp_max),
            rec.description.replace("|", "/"),
            str(rec.humidity),
            _format_number(rec.wind_speed),
        ]
        for rec in sorted_records
    ]

    table = _build_markdown_table(headers, rows)
    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    lines = [
        "# Прогноз погоды",
        "",
        "Отчёт сформирован автоматически на основе данных OpenWeatherMap, сохранённых в локальной БД SQLite.",
        "",
        f"**{location_label}:** {city}{coords_suffix}  ",
        f"**Период:** {start_date} – {end_date}  ",
        f"**Сформировано:** {generated_at}",
        "",
        table,
        "",
    ]
    return "\n".join(lines)


def export_to_markdown(
    records: Sequence[WeatherForecast],
    city: str,
    output_file: Optional[str] = None,
    lat: Optional[float] = None,
    lon: Optional[float] = None,
    location_source: str = "ip_api",
) -> Path:
    """Рендерит Markdown-отчёт и сохраняет его в файл."""
    target = (output_file or os.getenv("OUTPUT_FILE") or "weather_report.md").strip()
    output_path = Path(target).resolve()

    content = render_markdown_report(
        records=records,
        city=city,
        lat=lat,
        lon=lon,
        location_source=location_source,
    )

    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(content, encoding="utf-8")
    except OSError as exc:
        raise ExportError(f"Не удалось записать отчёт в файл {output_path}: {exc}") from exc

    logger.info("Markdown-отчёт успешно сохранён: %s", output_path)
    return output_path


if __name__ == "__main__":
    # Тестовый рендер таблицы в консоль на примере двух дней
    from datetime import date

    demo_records = [
        WeatherForecast(
            city="Kirov",
            forecast_date=date(2026, 12, 22),
            temp_min=-8.5,
            temp_max=-3.0,
            humidity=82,
            wind_speed=4.1,
            description="Небольшой снег",
        ),
        WeatherForecast(
            city="Kirov",
            forecast_date=date(2026, 12, 23),
            temp_min=-10.0,
            temp_max=-5.2,
            humidity=78,
            wind_speed=3.0,
            description="Переменная облачность",
        ),
    ]
    print(render_markdown_report(demo_records, city="Kirov", lat=58.5981, lon=49.6578))