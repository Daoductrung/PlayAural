"""Basta: simultaneous letter-and-categories word game."""

from dataclasses import dataclass, field
from datetime import datetime
import random
import re
import unicodedata

from ..base import Game, GameOptions, Player
from ..registry import register_game
from ...game_utils.actions import Action, ActionSet, EditboxInput, Visibility
from ...game_utils.game_result import GameResult, PlayerResult
from ...game_utils.options import IntOption, option_field
from ...game_utils.stats_helpers import (
    RATING_COMPETITORS_KEY,
    rating_competitors_from_scores,
)
from ...messages.localization import Localization
from ...ui.keybinds import KeybindState

CATEGORIES = ("name", "animal", "food", "place", "object", "profession")
LETTERS = "ABCDEFGHILMNOPRSTUV"
TICKS_PER_SECOND = 20
REVIEW_TICKS = 12 * TICKS_PER_SECOND
# Spanish bot answers: name, animal, food, place, object, profession.
BOT_WORDS = {
    "A": ("Ana", "ardilla", "arroz", "Acapulco", "anillo", "arquitecto"),
    "B": ("Bruno", "búfalo", "banana", "Bogotá", "botella", "bombero"),
    "C": ("Carmen", "caballo", "cereal", "Cancún", "cuchara", "carpintero"),
    "D": ("Daniel", "delfín", "durazno", "Durango", "dado", "dentista"),
    "E": ("Elena", "elefante", "ensalada", "España", "espejo", "electricista"),
    "F": ("Fernando", "foca", "frijoles", "Francia", "foco", "fotógrafo"),
    "G": ("Gabriela", "gato", "galletas", "Guadalajara", "guitarra", "granjero"),
    "H": ("Héctor", "hormiga", "huevo", "Hidalgo", "horno", "herrero"),
    "I": ("Isabel", "iguana", "infusión", "Italia", "imán", "ingeniero"),
    "L": ("Luis", "león", "limón", "Lima", "lámpara", "locutor"),
    "M": ("María", "mono", "mango", "México", "mesa", "médico"),
    "N": ("Nora", "nutria", "naranja", "Nayarit", "navaja", "notario"),
    "O": ("Óscar", "oso", "omelette", "Oaxaca", "olla", "obrero"),
    "P": ("Pablo", "perro", "pan", "Puebla", "plato", "panadero"),
    "R": ("Rosa", "ratón", "rosca", "Roma", "reloj", "reportero"),
    "S": ("Sofía", "serpiente", "sopa", "Sinaloa", "silla", "sastre"),
    "T": ("Tomás", "tigre", "taco", "Toluca", "teléfono", "taxista"),
    "U": ("Ulises", "urraca", "uvas", "Uruguay", "uniforme", "urbanista"),
    "V": ("Valeria", "vaca", "verduras", "Veracruz", "vaso", "veterinario"),
}


def normalize_answer(value: str) -> str:
    value = unicodedata.normalize("NFKD", value.strip().casefold())
    value = "".join(c for c in value if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", value)


@dataclass
class BastaPlayer(Player):
    answers: list[str] = field(default_factory=lambda: [""] * len(CATEGORIES))
    round_points: int = 0
    total_points: int = 0
    pending_round: int = 0
    bot_next_tick: int = 0
    bot_index: int = 0


@dataclass
class BastaOptions(GameOptions):
    rounds: int = option_field(IntOption(
        default=5, min_val=1, max_val=10, value_key="rounds",
        label="basta-set-rounds", prompt="basta-enter-rounds",
        change_msg="basta-option-changed-rounds",
        description="basta-desc-rounds"))
    seconds: int = option_field(IntOption(
        default=90, min_val=30, max_val=180, value_key="seconds",
        label="basta-set-seconds", prompt="basta-enter-seconds",
        change_msg="basta-option-changed-seconds",
        description="basta-desc-seconds"))


@dataclass
@register_game
class BastaGame(Game):
    players: list[BastaPlayer] = field(default_factory=list)
    options: BastaOptions = field(default_factory=BastaOptions)
    phase: str = "waiting"
    letter: str = ""
    used_letters: list[str] = field(default_factory=list)
    ticks_left: int = 0
    review_ticks: int = 0
    basta_player_id: str = ""
    winner_ids: list[str] = field(default_factory=list)

    @classmethod
    def get_name(cls): return "Basta"
    @classmethod
    def get_type(cls): return "basta"
    @classmethod
    def get_category(cls): return "misc"
    @classmethod
    def get_min_players(cls): return 2
    @classmethod
    def get_max_players(cls): return 8
    @classmethod
    def get_supported_leaderboards(cls):
        return ["wins", "total_score", "high_score", "rating", "games_played"]

    def create_player(self, player_id, name, is_bot=False):
        return BastaPlayer(id=player_id, name=name, is_bot=is_bot)

    def prestart_validate(self):
        errors = list(super().prestart_validate())
        if not 1 <= self.options.rounds <= 10:
            errors.append(("basta-error-rounds", {"value": self.options.rounds, "min": 1, "max": 10}))
        if not 30 <= self.options.seconds <= 180:
            errors.append(("basta-error-seconds", {"value": self.options.seconds, "min": 30, "max": 180}))
        return errors

    def create_turn_action_set(self, player):
        user = self.get_user(player)
        locale = user.locale if user else "en"
        actions = ActionSet(name="turn")
        for index, category in enumerate(CATEGORIES):
            actions.add(Action(
                id=f"answer_{index}",
                label=Localization.get(locale, f"basta-category-{category}"),
                handler="_action_answer", is_enabled="_is_answer_enabled",
                is_hidden="_is_answer_hidden", get_label="_get_answer_label",
                input_request=EditboxInput(prompt=f"basta-prompt-{category}"),
                show_in_actions_menu=False))
        actions.add(Action(
            id="call_basta", label=Localization.get(locale, "basta-call"),
            handler="_action_call_basta", is_enabled="_is_basta_enabled",
            is_hidden="_is_answer_hidden", show_in_actions_menu=False))
        actions.add(Action(
            id="basta_status", label=Localization.get(locale, "basta-status-action"),
            handler="_action_status", is_enabled="_is_status_enabled",
            is_hidden="_is_status_hidden", include_spectators=True,
            show_in_actions_menu=False))
        return actions

    def setup_keybinds(self):
        super().setup_keybinds()
        self.define_keybind("b", "Basta", ["call_basta"], state=KeybindState.ACTIVE)
        self.define_keybind("c", "Basta status", ["basta_status"],
                            state=KeybindState.ACTIVE, include_spectators=True)

    def _active(self):
        return [p for p in self.get_active_players() if isinstance(p, BastaPlayer)]

    def _is_answer_hidden(self, player, *, action_id=None):
        if self.status != "playing" or player.is_spectator:
            return Visibility.HIDDEN
        return Visibility.VISIBLE

    def _is_answer_enabled(self, player, *, action_id=None):
        if self.phase != "answering":
            return "basta-not-answering"
        return None

    def _is_basta_enabled(self, player, *, action_id=None):
        if self.phase != "answering":
            return "basta-not-answering"
        if not all(a.strip() for a in player.answers):
            return "basta-complete-first"
        return None

    def _is_status_hidden(self, player, *, action_id=None):
        return Visibility.VISIBLE if self.status == "playing" else Visibility.HIDDEN

    def _is_status_enabled(self, player, *, action_id=None):
        return None if self.status == "playing" else "action-not-playing"

    def _get_answer_label(self, player, action_id):
        index = int(action_id.rsplit("_", 1)[1])
        user = self.get_user(player)
        locale = user.locale if user else "en"
        category = Localization.get(locale, f"basta-category-{CATEGORIES[index]}")
        answer = player.answers[index].strip()
        if answer:
            return Localization.get(locale, "basta-answer-filled", category=category, answer=answer)
        return Localization.get(locale, "basta-answer-empty", category=category, letter=self.letter or "?")

    def _action_answer(self, player, input_value, action_id):
        if self.phase != "answering" or player.is_spectator:
            return
        if player.pending_round and player.pending_round != self.round:
            player.pending_round = 0
            user = self.get_user(player)
            if user:
                user.speak_l("basta-answer-expired", buffer="game")
                self.play_sound("game_basta/error.ogg")
            return
        player.pending_round = 0
        index = int(action_id.rsplit("_", 1)[1])
        answer = " ".join(str(input_value).strip().split())[:60]
        user = self.get_user(player)
        if answer and not self._valid(answer):
            if user:
                user.speak_l("basta-answer-invalid", buffer="game", letter=self.letter)
            self.play_sound("game_basta/error.ogg")
            self.refresh_menus(player)
            return
        player.answers[index] = answer
        if user:
            key = "basta-answer-saved" if answer else "basta-answer-cleared"
            user.speak_l(key, buffer="game",
                         category=lambda locale: Localization.get(locale, f"basta-category-{CATEGORIES[index]}"),
                         answer=answer)
        self.refresh_menus(player)
        if all(a.strip() for a in player.answers):
            self.request_menu_focus(player, "call_basta")

    def _valid(self, answer):
        normalized = normalize_answer(answer)
        return (len(normalized) >= 2 and normalized[0] == self.letter.casefold()
                and all(c.isalpha() or c in " -'" for c in normalized))

    def _action_call_basta(self, player, action_id):
        if self._is_basta_enabled(player) is not None:
            return
        self._close_round(player)

    def _action_status(self, player, action_id):
        user = self.get_user(player)
        if not user:
            return
        seconds = max(0, (self.ticks_left + TICKS_PER_SECOND - 1) // TICKS_PER_SECOND)
        user.speak_l("basta-status", buffer="game", round=self.round,
                     rounds=self.options.rounds, letter=self.letter or "?",
                     seconds=seconds, phase=self.phase)
        for p in sorted(self._active(), key=lambda x: -x.total_points):
            user.speak_l("basta-standing", buffer="game", player=p,
                         points=p.total_points)

    def on_start(self):
        self.status = "playing"
        self._sync_table_status()
        self.game_active = True
        self.round = 0
        self.used_letters = []
        self.winner_ids = []
        active = self._active()
        self._setup_team_manager_for_start("individual", active)
        self._team_manager.reset_all_scores()
        self.set_turn_players(active)
        for player in self.players:
            player.total_points = 0
            player.round_points = 0
            player.answers = [""] * len(CATEGORIES)
        self.broadcast_l("basta-game-start", buffer="game",
                         rounds=self.options.rounds, seconds=self.options.seconds)
        self._start_round()

    def _start_round(self):
        if self.round >= self.options.rounds:
            self._finish()
            return
        self.round += 1
        available = [c for c in LETTERS if c not in self.used_letters] or list(LETTERS)
        self.letter = random.choice(available)
        self.used_letters.append(self.letter)
        self.phase = "answering"
        self.ticks_left = self.options.seconds * TICKS_PER_SECOND
        self.review_ticks = 0
        self.basta_player_id = ""
        for player in self.players:
            player.answers = [""] * len(CATEGORIES)
            player.round_points = 0
            player.pending_round = 0
            player.bot_index = 0
            player.bot_next_tick = random.randint(100, 220)
        self.play_sound("game_basta/letter.ogg")
        self.broadcast_l("basta-round-start", buffer="game", round=self.round,
                         rounds=self.options.rounds, letter=self.letter,
                         seconds=self.options.seconds)
        self.refresh_menus()

    def _close_round(self, caller=None):
        if self.phase != "answering":
            return
        self.phase = "review"
        self.review_ticks = REVIEW_TICKS
        self.basta_player_id = caller.id if caller else ""
        self.play_sound("game_basta/basta.ogg")
        if caller:
            self.broadcast_personal_l(caller, "basta-you-called", "basta-player-called",
                                      buffer="game")
        else:
            self.broadcast_l("basta-time-up", buffer="game")
        self._score_round()
        self.refresh_menus()

    def _score_round(self):
        active = self._active()
        for index, category in enumerate(CATEGORIES):
            counts = {}
            for player in active:
                answer = player.answers[index]
                if answer and self._valid(answer):
                    key = normalize_answer(answer)
                    counts[key] = counts.get(key, 0) + 1
            for player in active:
                answer = player.answers[index]
                points = 0
                if answer and self._valid(answer):
                    points = 100 if counts[normalize_answer(answer)] == 1 else 50
                player.round_points += points
                self.broadcast_personal_l(
                    player, "basta-result-you", "basta-result-player", buffer="game",
                    category=lambda locale, c=category: Localization.get(locale, f"basta-category-{c}"),
                    answer=answer or "-", points=points)
        for player in active:
            player.total_points += player.round_points
            self._team_manager.add_to_team_score(player.name, player.round_points)
            self.broadcast_personal_l(player, "basta-round-total-you",
                                      "basta-round-total-player", buffer="game",
                                      points=player.round_points,
                                      total=player.total_points)
        self.play_sound("game_basta/points.ogg")

    def _finish(self):
        if self.status != "playing":
            return
        self.phase = "finished"
        active = self._active()
        best = max((p.total_points for p in active), default=0)
        winners = [p for p in active if p.total_points == best]
        self.winner_ids = [p.id for p in winners]
        self.play_sound("game_basta/victory.ogg")
        if len(winners) == 1:
            self.broadcast_personal_l(winners[0], "basta-you-win", "basta-winner",
                                      buffer="game", points=best)
        else:
            self.broadcast_l("basta-tie", buffer="game",
                             winners=", ".join(p.name for p in winners), points=best)
        self.finish_game()

    def on_tick(self):
        super().on_tick()
        self.process_scheduled_sounds()
        self.process_sequences()
        if self.status != "playing":
            return
        for player in self._active():
            pending = self._pending_actions.get(player.id, "")
            if pending.startswith("answer_") and not player.pending_round:
                player.pending_round = self.round
        if self.phase == "answering":
            self.ticks_left -= 1
            if self.ticks_left == 10 * TICKS_PER_SECOND:
                self.play_sound("game_basta/clock.ogg")
                self.broadcast_l("basta-ten-seconds", buffer="game")
            self._bot_tick()
            if self.phase == "answering" and self.ticks_left <= 0:
                self._close_round(None)
        elif self.phase == "review":
            self.review_ticks -= 1
            if self.review_ticks <= 0:
                self._start_round()

    def _bot_tick(self):
        for player in self._active():
            if not player.is_bot or self.phase != "answering":
                continue
            player.bot_next_tick -= 1
            if player.bot_next_tick > 0:
                continue
            player.bot_next_tick = random.randint(90, 180)
            if player.bot_index < len(CATEGORIES):
                index = player.bot_index
                player.bot_index += 1
                if random.random() > 0.12:
                    player.answers[index] = BOT_WORDS[self.letter][index]
            elif all(a.strip() for a in player.answers) and random.random() < 0.35:
                self._close_round(player)

    def bot_think(self, player):
        return None

    def build_game_result(self):
        active = self._active()
        scores = {p.name: p.total_points for p in active}
        winner = next((p for p in active if p.id in self.winner_ids), None)
        return GameResult(
            game_type=self.get_type(), timestamp=datetime.now().isoformat(),
            duration_ticks=self.sound_scheduler_tick,
            player_results=[PlayerResult.from_player(p) for p in active],
            custom_data={
                "winner_name": winner.name if winner and len(self.winner_ids) == 1 else None,
                "winner_ids": list(self.winner_ids),
                "winner_score": winner.total_points if winner else 0,
                "final_scores": scores,
                RATING_COMPETITORS_KEY: rating_competitors_from_scores(
                    ([p.id], p.total_points) for p in active),
                "rounds_played": self.round,
            })

    def format_end_screen(self, result, locale):
        lines = [Localization.get(locale, "game-final-scores")]
        for rank, (name, score) in enumerate(
                sorted(result.custom_data.get("final_scores", {}).items(),
                       key=lambda item: -item[1]), 1):
            lines.append(Localization.get(locale, "basta-line-format", rank=rank,
                                          player=name, points=score))
        return lines
