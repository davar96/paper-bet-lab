from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field


class BankrollConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    starting: float
    currency: str = "EUR"
    stake: float = 1.0
    stop_below: float = 50.0


class StrategyConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    min_edge: float = 0.05
    min_ev: float = 0.03
    max_bets_per_day: int = 5
    max_open_exposure_pct: float = 0.10
    min_volume: float = 500.0
    min_open_interest: float = 100.0
    max_spread: float = 0.05
    min_price: float = 0.10
    max_price: float = 0.90
    lookahead_hours: int = 48
    closing_window_minutes: int = 45
    min_minutes_to_start: int = 10


class TennisConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tours: list[str] = Field(default_factory=lambda: ["atp", "wta"])
    series: dict[str, str] = Field(
        default_factory=lambda: {
            "atp": "KXATPMATCH",
            "wta": "KXWTAMATCH",
        }
    )


class SportConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    series: dict[str, str] = Field(default_factory=dict)
    espn: dict[str, str] = Field(default_factory=dict)
    model: str | None = None
    rules: list[str] | None = None
    draw_market: bool = False
    min_volume: float | None = None
    min_open_interest: float | None = None
    max_spread: float | None = None
    min_price: float | None = None
    max_price: float | None = None

    def key_for_series(self, series_ticker: str) -> str | None:
        for key, value in self.series.items():
            if value == series_ticker:
                return key
        return None


def _default_sports() -> dict[str, SportConfig]:
    return {
        "tennis": SportConfig(
            series={"atp": "KXATPMATCH", "wta": "KXWTAMATCH"},
            model="tennis",
        )
    }


class SleeveConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    starting: float = 100.0
    rules: list[str] = Field(default_factory=lambda: ["model"])
    extra_sleeves: list[str] = Field(default_factory=list)
    retired_sleeves: list[str] = Field(default_factory=list)
    stop_below: float = 50.0


class DataConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kalshi_base_url: str = "https://api.elections.kalshi.com/trade-api/v2"
    sackmann_base_url: str = (
        "https://raw.githubusercontent.com/Aneeshers/tennis-sackmann-archive/main"
    )
    sackmann_start_year: int = 2010
    sackmann_end_year: int = 2026
    tennisdata_url: str = "https://tennis-data.co.uk/data.php"
    tennisdata_years: list[int] = Field(default_factory=lambda: [2026])
    nba_start_season: str = "2015-16"
    nba_end_season: str = "2026-27"
    soccer_start_year: int = 2015
    soccer_end_year: int = 2026
    soccer_leagues: list[str] = Field(
        default_factory=lambda: ["epl", "laliga", "bundesliga", "seriea", "ligue1"]
    )
    football_data_base_url: str = "https://www.football-data.co.uk/mmz4281"
    ufc_results_url: str = (
        "https://raw.githubusercontent.com/Greco1899/scrape_ufc_stats/"
        "main/ufc_fight_results.csv"
    )
    ufc_events_url: str = (
        "https://raw.githubusercontent.com/Greco1899/scrape_ufc_stats/"
        "main/ufc_event_details.csv"
    )
    ucl_base_url: str = (
        "https://raw.githubusercontent.com/openfootball/champions-league/"
        "master"
    )
    ucl_start_year: int = 2015
    ucl_end_year: int = 2025


class ModelConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str = "elo-v1.0"
    k_factor: float = 32.0
    min_matches: int = 10
    calibration_train_start: str = "2015-01-01"
    calibration_train_end: str = "2023-12-31"
    calibration_test_start: str = "2024-01-01"
    calibration_test_end: str = "2026-12-31"
    fuzzy_name_threshold: int = 90


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bankroll: BankrollConfig
    strategy: StrategyConfig
    tennis: TennisConfig
    data: DataConfig
    model: ModelConfig
    sports: dict[str, SportConfig] = Field(default_factory=_default_sports)
    sleeves: SleeveConfig = Field(default_factory=SleeveConfig)

    def rules_for(self, sport: str) -> list[str]:
        """Active rules for a sport, honouring a per-sport override."""
        sport_config = self.sports.get(sport)
        if sport_config is not None and sport_config.rules is not None:
            return list(sport_config.rules)
        return list(self.sleeves.rules)


@dataclass(frozen=True)
class AppContext:
    root: Path
    config: Config

    @property
    def db_path(self) -> Path:
        return self.root / "data" / "paper.db"

    @property
    def model_dir(self) -> Path:
        return self.root / "data" / "model"

    def sport_model_dir(self, sport: str) -> Path:
        return self.model_dir / sport

    @property
    def raw_dir(self) -> Path:
        return self.root / "data" / "raw"

    @property
    def processed_dir(self) -> Path:
        return self.root / "data" / "processed"

    @property
    def reports_dir(self) -> Path:
        return self.root / "reports"


def project_root() -> Path:
    return Path(os.environ.get("PAPERLAB_ROOT", Path.cwd())).resolve()


def load_context(config_path: str | Path | None = None) -> AppContext:
    root = project_root()
    path = Path(config_path) if config_path else Path(
        os.environ.get("PAPERLAB_CONFIG", root / "config.yaml")
    )
    if not path.is_absolute():
        path = root / path
    with path.open("r", encoding="utf-8") as handle:
        raw = yaml.safe_load(handle)
    return AppContext(root=root, config=Config.model_validate(raw))
