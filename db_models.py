"""ORM-модели SQLAlchemy и операции работы с базой данных SQLite."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Optional, Sequence

from dotenv import load_dotenv
from sqlalchemy import Date, DateTime, Float, Integer, String, UniqueConstraint, create_engine, select
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from weather_client import DailyForecast

logger = logging.getLogger(__name__)


class DatabaseError(Exception):
    """Ошибка при работе с базой данных."""


class Base(DeclarativeBase):
    """Базовый класс для всех ORM-моделей."""


class WeatherForecast(Base):
    """Таблица прогноза погоды weather_forecast."""

    __tablename__ = "weather_forecast"
    __table_args__ = (
        UniqueConstraint("city", "forecast_date", name="uq_city_forecast_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    city: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    forecast_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    temp_min: Mapped[float] = mapped_column(Float, nullable=False)
    temp_max: Mapped[float] = mapped_column(Float, nullable=False)
    humidity: Mapped[int] = mapped_column(Integer, nullable=False)
    wind_speed: Mapped[float] = mapped_column(Float, nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    def __repr__(self) -> str:
        return (
            f"WeatherForecast(city={self.city!r}, date={self.forecast_date}, "
            f"temp={self.temp_min}..{self.temp_max}°C)"
        )


@dataclass(frozen=True)
class SaveStats:
    """Статистика сохранения прогноза в БД."""

    inserted: int
    skipped: int


def build_database_url(
    db_url: Optional[str] = None,
    db_user: Optional[str] = None,
    db_password: Optional[str] = None,
) -> str:
    """Формирует URL подключения к БД из переменных окружения."""
    raw_url = (db_url or os.getenv("DB_URL") or "sqlite:///weather_lab.db").strip()
    user = db_user if db_user is not None else os.getenv("DB_USER")
    password = db_password if db_password is not None else os.getenv("DB_PASSWORD")

    try:
        parsed = make_url(raw_url)
    except Exception as exc:
        raise DatabaseError(f"Некорректный формат DB_URL ({raw_url!r}): {exc}") from exc

    # Для клиент-серверных СУБД (PostgreSQL, MySQL) подставляем логин/пароль из env,
    # если они не были указаны прямо в DB_URL. Для SQLite они не требуются.
    if parsed.drivername != "sqlite" and user and not parsed.username:
        parsed = parsed.set(username=user, password=password or None)

    return parsed.render_as_string(hide_password=False)


def init_db(db_url: Optional[str] = None) -> tuple[Engine, sessionmaker[Session]]:
    """Создаёт движок SQLAlchemy, инициализирует таблицы и возвращает фабрику сессий."""
    resolved_url = build_database_url(db_url=db_url)
    try:
        engine = create_engine(resolved_url, echo=False, future=True)
        Base.metadata.create_all(engine)
        session_factory = sessionmaker(bind=engine, expire_on_commit=False)
        logger.info("База данных инициализирована: %s", make_url(resolved_url).render_as_string(hide_password=True))
        return engine, session_factory
    except SQLAlchemyError as exc:
        raise DatabaseError(f"Не удалось инициализировать базу данных: {exc}") from exc


def save_forecasts(
    session_factory: sessionmaker[Session],
    forecasts: Sequence[DailyForecast],
) -> SaveStats:
    """Сохраняет прогнозы в БД, пропуская дубликаты по паре (city, forecast_date)."""
    inserted = 0
    skipped = 0

    try:
        with session_factory() as session:
            for item in forecasts:
                exists_stmt = select(WeatherForecast.id).where(
                    WeatherForecast.city == item.city,
                    WeatherForecast.forecast_date == item.forecast_date,
                )
                if session.execute(exists_stmt).scalar_one_or_none() is not None:
                    skipped += 1
                    logger.debug(
                        "Запись уже существует, пропускаем: %s / %s",
                        item.city,
                        item.forecast_date,
                    )
                    continue

                record = WeatherForecast(
                    city=item.city,
                    forecast_date=item.forecast_date,
                    temp_min=item.temp_min,
                    temp_max=item.temp_max,
                    humidity=item.humidity,
                    wind_speed=item.wind_speed,
                    description=item.description,
                )
                session.add(record)
                inserted += 1

            session.commit()
    except SQLAlchemyError as exc:
        raise DatabaseError(f"Ошибка при сохранении прогноза в БД: {exc}") from exc

    logger.info("Сохранение в БД завершено: добавлено=%d, пропущено дубликатов=%d", inserted, skipped)
    return SaveStats(inserted=inserted, skipped=skipped)


def get_city_forecasts(
    session_factory: sessionmaker[Session],
    city: str,
    from_date: Optional[date] = None,
    limit: Optional[int] = None,
) -> list[WeatherForecast]:
    """Возвращает прогнозы по городу из БД, отсортированные по дате."""
    try:
        with session_factory() as session:
            stmt = (
                select(WeatherForecast)
                .where(WeatherForecast.city == city)
                .order_by(WeatherForecast.forecast_date.asc())
            )
            if from_date is not None:
                stmt = stmt.where(WeatherForecast.forecast_date >= from_date)
            if limit is not None:
                stmt = stmt.limit(limit)

            return list(session.scalars(stmt).all())
    except SQLAlchemyError as exc:
        raise DatabaseError(f"Ошибка при чтении прогноза из БД: {exc}") from exc


if __name__ == "__main__":
    # Локальная самопроверка ORM и защиты от дубликатов (в памяти, без засорения weather_lab.db)
    load_dotenv()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    _, factory = init_db("sqlite:///:memory:")
    sample = [
        DailyForecast("Kirov", date(2026, 12, 22), -8.5, -3.2, 82, 4.1, "Снег"),
        DailyForecast("Kirov", date(2026, 12, 23), -10.0, -5.0, 78, 3.5, "Облачно"),
    ]
    first_run = save_forecasts(factory, sample)
    second_run = save_forecasts(factory, sample)
    rows = get_city_forecasts(factory, "Kirov")
    print(f"1-я вставка: {first_run}")
    print(f"2-я вставка (проверка дубликатов): {second_run}")
    print(f"Прочитано из БД ({len(rows)} шт.): {rows}")