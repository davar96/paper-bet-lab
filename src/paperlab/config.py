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


class EventTimeConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    durations_hours: dict[str, float] = Field(default_factory=dict)
    closing_horizons_minutes: list[int] = Field(
        default_factory=lambda: [1440, 360, 105]
    )
    primary_horizon_minutes: int = 360
    validity_margin_minutes: int = 30


class ExecutionConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: str = "taker"
    taker_fee_rate: float = 0.07
    maker_fee_rate: float = 0.0175
    maker_adverse_selection_pp: float = 0.0
    shadow_maker: bool = True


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


def _default_odds_sport_keys() -> list[str]:
    # Chosen by measured Unibet margin, not by reputation. Everything here sits at
    # or below ~2.5% per side, which is where a qualifying edge can actually
    # exist; anything above ~3% needs a 4%+ edge and has never produced a bet.
    # Scanned once a day rather than twice so twelve competitions fit the credit
    # budget. See PREREGISTRATION.md.
    return [
        "soccer_belgium_first_div",
        "soccer_epl",
        "soccer_germany_bundesliga",
        "soccer_efl_champ",
        "soccer_uefa_champs_league",
        "soccer_uefa_europa_league",
        "soccer_uefa_europa_conference_league",
        "soccer_argentina_primera_division",
        "soccer_france_ligue_two",
        "soccer_brazil_campeonato",
        "soccer_brazil_serie_b",
        "soccer_sweden_allsvenskan",
    ]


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
    football_leagues: list[str] = Field(
        default_factory=lambda: [
            "epl",
            "laliga",
            "bundesliga",
            "seriea",
            "ligue1",
            "eng_championship",
            "eng_league_one",
            "bundesliga2",
            "ligue2",
            "serie_b",
            "segunda",
            "eredivisie",
            "portugal",
            "belgium",
            "turkey",
            "greece",
            "scotland_prem",
        ]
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
    odds_sport_keys: list[str] = Field(default_factory=_default_odds_sport_keys)
    valuebet_cushion: float = 0.01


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
    event_time: EventTimeConfig = Field(default_factory=EventTimeConfig)
    execution: ExecutionConfig = Field(default_factory=ExecutionConfig)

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


def load_dotenv(root: Path) -> None:
    """Read ``<root>/.env`` into the environment without overriding exports.

    The launchd agents run ``/bin/zsh -lc`` and therefore inherit nothing from
    an interactive shell; a project ``.env`` gives the CLI and the automations
    one place to find secrets such as ``THE_ODDS_API_KEY``.
    """
    path = root / ".env"
    if not path.exists():
        return
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for line in lines:
        text = line.strip()
        if not text or text.startswith("#") or "=" not in text:
            continue
        key, value = text.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def load_context(config_path: str | Path | None = None) -> AppContext:
    root = project_root()
    load_dotenv(root)
    path = Path(config_path) if config_path else Path(
        os.environ.get("PAPERLAB_CONFIG", root / "config.yaml")
    )
    if not path.is_absolute():
        path = root / path
    with path.open("r", encoding="utf-8") as handle:
        raw = yaml.safe_load(handle)
    return AppContext(root=root, config=Config.model_validate(raw))
