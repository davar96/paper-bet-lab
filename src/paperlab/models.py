from __future__ import annotations

from dataclasses import dataclass

from .config import AppContext
from .kalshi import Event
from .model import TennisModel
from .nba import NBAModel
from .soccer import SoccerModel
from .soccer_v2 import SoccerV2Model
from .tennis_v2 import TennisV2Model
from .ufc import UFCModel


@dataclass
class ModelRegistry:
    tennis: TennisModel | None = None
    nba: NBAModel | None = None
    soccer: SoccerModel | None = None
    ufc: UFCModel | None = None
    soccer_v2: SoccerV2Model | None = None
    tennis_v2: TennisV2Model | None = None

    @classmethod
    def load(cls, ctx: AppContext) -> "ModelRegistry":
        tennis = None
        try:
            tennis = TennisModel.load(ctx)
        except Exception:  # noqa: BLE001 - missing tennis artifacts are non-fatal
            tennis = None
        return cls(
            tennis=tennis,
            nba=NBAModel.load(ctx),
            soccer=SoccerModel.load(ctx),
            ufc=UFCModel.load(ctx),
            soccer_v2=SoccerV2Model.load(ctx),
            tennis_v2=TennisV2Model.load(ctx),
        )

    def version_for(self, event: Event) -> str:
        if event.sport == "tennis" and self.tennis is not None:
            return self.tennis.version
        if event.sport == "nba" and self.nba is not None:
            return self.nba.version
        if event.sport == "soccer" and self.soccer is not None:
            return self.soccer.version
        if event.sport == "ufc" and self.ufc is not None:
            return self.ufc.version
        return "market-control"

    def probabilities(self, event: Event) -> dict[str, float] | None:
        if event.sport == "tennis":
            return self._tennis(event)
        if event.sport == "nba":
            return self._nba(event)
        if event.sport == "soccer":
            return self._soccer(event)
        if event.sport == "ufc":
            return self._ufc(event)
        return None

    def v2_probabilities(self, event: Event) -> dict[str, float] | None:
        if event.sport == "soccer" and self.soccer_v2 is not None:
            if not event.home_team or not event.away_team or not event.league:
                return None
            draw = event.draw_outcome
            if draw is None:
                return None
            prediction = self.soccer_v2.predict(
                event.league, event.home_team, event.away_team
            )
            if prediction is None:
                return None
            return {
                event.home_team: prediction["home"],
                draw: prediction["draw"],
                event.away_team: prediction["away"],
            }
        if event.sport == "tennis" and self.tennis_v2 is not None:
            if len(event.markets) != 2:
                return None
            first, second = event.markets
            surface = None
            if event.tournament:
                from .surfaces import infer_surface

                surface = infer_surface(event.tournament)
            prediction = self.tennis_v2.predict(
                first.player, second.player, surface
            )
            if prediction is None:
                return None
            return {
                first.player: prediction[0],
                second.player: prediction[1],
            }
        return None

    def v2_version(self, event: Event) -> str:
        if event.sport == "soccer" and self.soccer_v2 is not None:
            return self.soccer_v2.version
        if event.sport == "tennis" and self.tennis_v2 is not None:
            return self.tennis_v2.version
        return "v2-market-control"

    @staticmethod
    def v2_sleeve(event: Event) -> str | None:
        if event.sport == "soccer":
            return "soccer_v2_model"
        if event.sport == "tennis":
            return "tennis_v2_model"
        return None

    def _tennis(self, event: Event) -> dict[str, float] | None:
        model = self.tennis
        if model is None or len(event.markets) != 2:
            return None
        first, second = event.markets
        prediction = model.predict(first.player, second.player)
        if prediction is None:
            return None
        first_resolved = model.resolve(first.player)
        if first_resolved == prediction.player_a:
            values = {
                first.player: prediction.probability_a,
                second.player: prediction.probability_b,
            }
        else:
            values = {
                first.player: prediction.probability_b,
                second.player: prediction.probability_a,
            }
        return values

    def _nba(self, event: Event) -> dict[str, float] | None:
        model = self.nba
        if model is None or not event.home_team or not event.away_team:
            return None
        if len(event.markets) != 2:
            return None
        prediction = model.predict(event.home_team, event.away_team)
        if prediction is None:
            return None
        return {
            event.home_team: prediction[0],
            event.away_team: prediction[1],
        }

    def _soccer(self, event: Event) -> dict[str, float] | None:
        model = self.soccer
        if (
            model is None
            or not event.home_team
            or not event.away_team
            or not event.league
        ):
            return None
        draw = event.draw_outcome
        if draw is None:
            return None
        prediction = model.predict(
            event.league, event.home_team, event.away_team
        )
        if prediction is None:
            return None
        return {
            event.home_team: prediction["home"],
            draw: prediction["draw"],
            event.away_team: prediction["away"],
        }

    def _ufc(self, event: Event) -> dict[str, float] | None:
        model = self.ufc
        if model is None or len(event.markets) != 2:
            return None
        first, second = event.markets
        prediction = model.predict(first.player, second.player)
        if prediction is None:
            return None
        return {
            first.player: prediction[0],
            second.player: prediction[1],
        }
