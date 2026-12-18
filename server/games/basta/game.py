"""Basta: simultaneous letter-and-categories word game.

Final version: express/classic/expert modes, an optional judge phase
(vote or host decides challenges), background music, a full actions
menu (status, scores, rules, challenge, vote, finish judging) and a
final summary screen.
"""

from dataclasses import dataclass, field
from datetime import datetime
import random
import re
import unicodedata

from ..base import Game, GameOptions, Player
from ..registry import register_game
from ...game_utils.actions import Action, ActionSet, EditboxInput, MenuInput, Visibility
from ...game_utils.game_result import GameResult, PlayerResult
from ...game_utils.options import BoolOption, IntOption, MenuOption, option_field
from ...game_utils.stats_helpers import (
    RATING_COMPETITORS_KEY,
    rating_competitors_from_scores,
)
from ...messages.localization import Localization
from ...ui.keybinds import KeybindState

CATEGORIES = (
    "name",
    "animal",
    "food",
    "place",
    "object",
    "profession",
    "color",
    "verb",
)
MODE_CATEGORY_COUNT = {"express": 4, "classic": 6, "expert": 8}
LETTERS = "ABCDEFGHILMNOPRSTUV"
TICKS_PER_SECOND = 20
REVIEW_TICKS = 12 * TICKS_PER_SECOND
JUDGING_TICKS = 45 * TICKS_PER_SECOND
CHALLENGE_BONUS = 25
MUSIC_PATH = "game_pig/mus.ogg"
# Spanish bot answers: name, animal, food, place, object, profession, color, verb.
BOT_WORDS = {
    "A": ("Ana", "ardilla", "arroz", "Acapulco", "anillo", "arquitecto", "azul", "andar"),
    "B": ("Bruno", "búfalo", "banana", "Bogotá", "botella", "bombero", "blanco", "bailar"),
    "C": ("Carmen", "caballo", "cereal", "Cancún", "cuchara", "carpintero", "café", "cantar"),
    "D": ("Daniel", "delfín", "durazno", "Durango", "dado", "dentista", "dorado", "dormir"),
    "E": ("Elena", "elefante", "ensalada", "España", "espejo", "electricista", "escarlata", "escribir"),
    "F": ("Fernando", "foca", "frijoles", "Francia", "foco", "fotógrafo", "fucsia", "freír"),
    "G": ("Gabriela", "gato", "galletas", "Guadalajara", "guitarra", "granjero", "gris", "ganar"),
    "H": ("Héctor", "hormiga", "huevo", "Hidalgo", "horno", "herrero", "hueso", "hablar"),
    "I": ("Isabel", "iguana", "infusión", "Italia", "imán", "ingeniero", "índigo", "ir"),
    "L": ("Luis", "león", "limón", "Lima", "lámpara", "locutor", "lila", "leer"),
    "M": ("María", "mono", "mango", "México", "mesa", "médico", "morado", "mirar"),
    "N": ("Nora", "nutria", "naranja", "Nayarit", "navaja", "notario", "negro", "nadar"),
    "O": ("Óscar", "oso", "omelette", "Oaxaca", "olla", "obrero", "ocre", "oír"),
    "P": ("Pablo", "perro", "pan", "Puebla", "plato", "panadero", "púrpura", "pintar"),
    "R": ("Rosa", "ratón", "rosca", "Roma", "reloj", "reportero", "rojo", "reír"),
    "S": ("Sofía", "serpiente", "sopa", "Sinaloa", "silla", "sastre", "salmón", "saltar"),
    "T": ("Tomás", "tigre", "taco", "Toluca", "teléfono", "taxista", "turquesa", "tocar"),
    "U": ("Ulises", "urraca", "uvas", "Uruguay", "uniforme", "urbanista", "ultravioleta", "usar"),
    "V": ("Valeria", "vaca", "verduras", "Veracruz", "vaso", "veterinario", "verde", "volar"),
}


def normalize_answer(value: str) -> str:
    value = unicodedata.normalize("NFKD", value.strip().casefold())
    value = "".join(c for c in value if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", value)


def valid_answer(answer: str, letter: str) -> bool:
    answer = (answer or "").strip()
    if not answer or not re.fullmatch(r"[A-Za-zÀ-ÿ' -]+", answer):
        return False
    return normalize_answer(answer).startswith(normalize_answer(letter))


@dataclass
class BastaPlayer(Player):
    answers: list[str] = field(default_factory=lambda: [""] * len(CATEGORIES))
    round_points: int = 0
    total_points: int = 0
    pending_round: int = 0
    bot_next_tick: int = 0
    bot_index: int = 0
    basta_calls: int = 0
    valid_answers: int = 0
    challenges_won: int = 0


@dataclass
class BastaOptions(GameOptions):
    mode: str = option_field(
        MenuOption(
            default="classic",
            label="basta-option-mode",
            prompt="basta-option-mode-prompt",
            change_msg="basta-option-mode-changed",
            value_key="value",
            choices=[
                ("express", "basta-mode-express"),
                ("classic", "basta-mode-classic"),
                ("expert", "basta-mode-expert"),
            ],
        )
    )
    judge: str = option_field(
        MenuOption(
            default="vote",
            label="basta-option-judge",
            prompt="basta-option-judge-prompt",
            change_msg="basta-option-judge-changed",
            value_key="value",
            choices=[
                ("off", "basta-judge-off"),
                ("vote", "basta-judge-vote"),
                ("host", "basta-judge-host"),
            ],
        )
    )
    music: bool = option_field(
        BoolOption(
            default=True,
            label="basta-option-music",
            prompt="basta-option-music-prompt",
            change_msg="basta-option-music-changed",
            value_key="value",
        )
    )
    rounds: int = option_field(
        IntOption(
            default=5,
            min_val=1,
            max_val=10,
            label="basta-option-rounds",
            prompt="basta-option-rounds-prompt",
            change_msg="basta-option-rounds-changed",
            value_key="value",
        )
    )
    seconds: int = option_field(
        IntOption(
            default=90,
            min_val=30,
            max_val=180,
            label="basta-option-seconds",
            prompt="basta-option-seconds-prompt",
            change_msg="basta-option-seconds-changed",
            value_key="value",
        )
    )


@dataclass
@register_game
class BastaGame(Game):
    name = "Basta"
    type = "basta"
    category = "misc"

    @classmethod
    def get_name(cls):
        return "Basta"

    @classmethod
    def get_type(cls):
        return "basta"

    @classmethod
    def get_category(cls):
        return "misc"

    @classmethod
    def get_min_players(cls):
        return 2

    @classmethod
    def get_max_players(cls):
        return 8
    min_players = 2
    max_players = 8
    options_class = BastaOptions
    player_class = BastaPlayer

    def create_player(self, player_id: str, name: str, is_bot: bool = False) -> BastaPlayer:
        return BastaPlayer(id=player_id, name=name, is_bot=is_bot)
    players: list[BastaPlayer] = field(default_factory=list)
    options: BastaOptions = field(default_factory=BastaOptions)
    phase: str = "waiting"
    round: int = 0
    letter: str = ""
    used_letters: list[str] = field(default_factory=list)
    ticks_left: int = 0
    review_ticks: int = 0
    judging_ticks: int = 0
    basta_player_id: str | None = None
    winner_ids: list[str] = field(default_factory=list)
    challenged_by: list[str] = field(default_factory=list)
    invalidated: list[str] = field(default_factory=list)
    challenge_adjustments: dict[str, int] = field(default_factory=dict)
    pending_challenger_id: str | None = None
    pending_target_id: str | None = None
    pending_category: int = -1
    votes: dict[str, str] = field(default_factory=dict)

    def prestart_validate(self):
        errors = []
        if not 1 <= self.options.rounds <= 10:
            errors.append(("basta-error-rounds", {"value": self.options.rounds, "min": 1, "max": 10}))
        if not 30 <= self.options.seconds <= 180:
            errors.append(("basta-error-seconds", {"value": self.options.seconds, "min": 30, "max": 180}))
        if self.options.mode not in MODE_CATEGORY_COUNT:
            errors.append(("basta-error-mode", {}))
        if self.options.judge not in ("off", "vote", "host"):
            errors.append(("basta-error-judge", {}))
        return errors

    def category_count(self):
        return MODE_CATEGORY_COUNT.get(self.options.mode, 6)

    def active_categories(self):
        return list(enumerate(CATEGORIES[: self.category_count()]))

    def _answer_at(self, player, index):
        return player.answers[index] if index < len(player.answers) else ""

    def _mode_label(self, locale):
        return Localization.get(locale, f"basta-mode-{self.options.mode}")

    def _judge_label(self, locale):
        return Localization.get(locale, f"basta-judge-{self.options.judge}")

    def _music_label(self, locale):
        key = "basta-music-on" if self.options.music else "basta-music-off"
        return Localization.get(locale, key)

    def _broadcast_personal_l(self, key, params_fn, buffer="game"):
        for player in self.get_active_players():
            user = self.get_user(player)
            if user is not None:
                user.speak_l(key, buffer=buffer, **params_fn(user.locale))

    def refresh_action_menus(self):
        for player in self.get_active_players():
            self.refresh_menus(player)

    def setup_keybinds(self):
        for i, category in enumerate(CATEGORIES):
            self.define_keybind(str(i + 1), Localization.get("en", f"basta-category-{category}"), [f"answer_{i}"], state=KeybindState.ACTIVE)
        self.define_keybind("b", Localization.get("en", "basta-call"), ["call_basta"], state=KeybindState.ACTIVE)
        self.define_keybind("j", Localization.get("en", "basta-challenge-action"), ["challenge"], state=KeybindState.ACTIVE)
        self.define_keybind("v", Localization.get("en", "basta-vote-action"), ["vote"], state=KeybindState.ACTIVE)
        self.define_keybind("f", Localization.get("en", "basta-finish-judging-action"), ["finish_judging"], state=KeybindState.ACTIVE)
        self.define_keybind("c", Localization.get("en", "basta-status-action"), ["check_status"], state=KeybindState.ACTIVE, include_spectators=True)
        self.define_keybind("s", Localization.get("en", "basta-scores-action"), ["scores"], state=KeybindState.ACTIVE, include_spectators=True)
        self.define_keybind("r", Localization.get("en", "basta-rules-action"), ["rules"], state=KeybindState.ACTIVE, include_spectators=True)

    def create_turn_action_set(self, player):
        actions = []
        for index, category in self.active_categories():
            actions.append(
                Action(
                    id=f"answer_{index}",
                    label=f"basta-category-{category}",
                    handler="_action_answer",
                    input_request=EditboxInput(
                        prompt=f"basta-prompt-{category}",
                        default=self._answer_at(player, index),
                    ),
                    show_in_actions_menu=True, is_enabled=None, is_hidden=None,
                )
            )
        actions.append(
            Action(
                id="call_basta",
                label="basta-call",
                handler="_action_call_basta",
                show_in_actions_menu=True, is_enabled=None, is_hidden=None,
            )
        )
        actions.append(
            Action(
                id="challenge",
                label="basta-challenge-action",
                handler="_action_challenge",
                input_request=MenuInput(
                    prompt="basta-judge-challenge-prompt",
                    options="_challenge_options",
                    option_label="_challenge_option_label",
                ),
                show_in_actions_menu=True, is_enabled=None, is_hidden=None,
            )
        )
        actions.append(
            Action(
                id="vote",
                label="basta-vote-action",
                handler="_action_vote",
                input_request=MenuInput(
                    prompt="basta-judge-vote-prompt",
                    options="_vote_options",
                    option_label="_vote_option_label",
                ),
                show_in_actions_menu=True, is_enabled=None, is_hidden=None,
            )
        )
        actions.append(
            Action(
                id="finish_judging",
                label="basta-finish-judging-action",
                handler="_action_finish_judging",
                show_in_actions_menu=True, is_enabled=None, is_hidden=None,
            )
        )
        actions.append(
            Action(
                id="check_status",
                label="basta-status-action",
                handler="_action_check_status",
                show_in_actions_menu=True, is_enabled=None, is_hidden=None,
            )
        )
        actions.append(
            Action(
                id="scores",
                label="basta-scores-action",
                handler="_action_scores",
                show_in_actions_menu=True, is_enabled=None, is_hidden=None,
            )
        )
        actions.append(
            Action(
                id="rules",
                label="basta-rules-action",
                handler="_action_rules",
                show_in_actions_menu=True, is_enabled=None, is_hidden=None,
            )
        )
        action_set = ActionSet(name='turn')
        for action in actions:
            action_set.add(action)
        return action_set

    def _complete(self, player):
        return all(
            valid_answer(self._answer_at(player, index), self.letter)
            for index, _category in self.active_categories()
        )

    def _action_answer(self, player, input_value=None, action=None):
        user = self.get_user(player)
        if self.phase != "answering":
            if user:
                user.speak_l("basta-not-answering")
            return
        if player.pending_round and player.pending_round != self.round:
            player.pending_round = 0
            if user:
                user.speak_l("basta-answer-expired")
            return
        player.pending_round = 0
        index = int(action.rsplit("_", 1)[1])
        if index >= self.category_count():
            return
        while len(player.answers) < len(CATEGORIES):
            player.answers.append("")
        answer = (input_value or "").strip()
        category = CATEGORIES[index]
        if not answer:
            player.answers[index] = ""
            if user:
                user.speak_l("basta-answer-cleared", category=Localization.get(user.locale, f"basta-category-{category}"))
            self.refresh_action_menus()
            return
        if not valid_answer(answer, self.letter):
            if user:
                user.speak_l("basta-answer-invalid", letter=self.letter)
            return
        player.answers[index] = answer
        self.play_sound_to(player, "game_basta/answer.ogg")
        if user:
            user.speak_l(
                "basta-answer-saved",
                category=Localization.get(user.locale, f"basta-category-{category}"),
                answer=answer,
            )
        self.refresh_action_menus()

    def _action_call_basta(self, player, input_value=None, action=None):
        user = self.get_user(player)
        if self.phase != "answering":
            if user:
                user.speak_l("basta-not-answering")
            return
        if not self._complete(player):
            if user:
                user.speak_l("basta-complete-first", count=self.category_count())
            return
        self._close_round(player)

    def _action_check_status(self, player, input_value=None, action=None):
        user = self.get_user(player)
        if not user:
            return
        answers = ", ".join(
            f"{Localization.get(user.locale, 'basta-category-' + category)}: "
            f"{self._answer_at(player, index) or '-'}"
            for index, category in self.active_categories()
        )
        seconds = max(0, self.ticks_left // TICKS_PER_SECOND)
        if self.phase == "judging":
            seconds = max(0, self.judging_ticks // TICKS_PER_SECOND)
        standings = ", ".join(
            f"{p.name}: {p.total_points}"
            for p in sorted(self.get_active_players(), key=lambda p: -p.total_points)
        )
        user.speak_l(
            "basta-status",
            round=self.round,
            rounds=self.options.rounds,
            letter=self.letter or "-",
            seconds=seconds,
            phase=self.phase,
            mode=self._mode_label(user.locale),
            judge=self._judge_label(user.locale),
            categories=self.category_count(),
            answers=answers,
            standings=standings,
        )

    def _action_scores(self, player, input_value=None, action=None):
        user = self.get_user(player)
        if not user:
            return
        for ranked in sorted(self.get_active_players(), key=lambda p: -p.total_points):
            user.speak_l(
                "basta-standing", player=ranked.name, points=ranked.total_points
            )

    def _action_rules(self, player, input_value=None, action=None):
        user = self.get_user(player)
        if user:
            user.speak_l(
                "basta-rules",
                mode=self._mode_label(user.locale),
                categories=self.category_count(),
                judge=self._judge_label(user.locale),
                music=self._music_label(user.locale),
                rounds=self.options.rounds,
                seconds=self.options.seconds,
            )

    # Judge phase -------------------------------------------------------
    def _host_player(self):
        host_name = getattr(self, "host", None)
        for player in self.get_active_players():
            if player.name == host_name:
                return player
        active = self.get_active_players()
        return active[0] if active else None

    def _challengeable(self, player):
        options = []
        for target in self.get_active_players():
            if target.id == player.id:
                continue
            for index, _category in self.active_categories():
                key = f"{target.id}:{index}"
                if key in self.invalidated:
                    continue
                if valid_answer(self._answer_at(target, index), self.letter):
                    options.append(key)
        return options

    def _challenge_options(self, player):
        if self.phase != "judging" or self.pending_challenger_id is not None:
            return []
        if player.id in self.challenged_by:
            return []
        return self._challengeable(player)

    def _challenge_option_label(self, player, value):
        target_id, _, index_text = value.partition(":")
        target = next((p for p in self.get_active_players() if p.id == target_id), None)
        if target is None or not index_text.isdigit():
            return value
        index = int(index_text)
        user = self.get_user(player)
        locale = user.locale if user else "en"
        category = Localization.get(locale, f"basta-category-{CATEGORIES[index]}")
        return f"{target.name} - {category}: {self._answer_at(target, index)}"

    def _eligible_voters(self):
        if self.pending_challenger_id is None:
            return []
        host = self._host_player()
        if (
            self.options.judge == "host"
            and host is not None
            and self.pending_target_id != host.id
        ):
            return [host]
        return [p for p in self.get_active_players() if p.id != self.pending_challenger_id]

    def _vote_options(self, player):
        if self.phase != "judging" or self.pending_challenger_id is None:
            return []
        if player.id in self.votes or player not in self._eligible_voters():
            return []
        return ["accept", "reject"]

    def _vote_option_label(self, player, value):
        user = self.get_user(player)
        locale = user.locale if user else "en"
        return Localization.get(locale, f"basta-judge-vote-{value}")

    def _action_challenge(self, player, input_value=None, action=None):
        if not self._start_challenge(player, input_value or ""):
            user = self.get_user(player)
            if user:
                user.speak_l("basta-judge-not-available")

    def _start_challenge(self, player, value):
        if self.phase != "judging" or self.pending_challenger_id is not None:
            return False
        if player.id in self.challenged_by or value not in self._challengeable(player):
            return False
        target_id, _, index_text = value.partition(":")
        target = next((p for p in self.get_active_players() if p.id == target_id), None)
        if target is None:
            return False
        index = int(index_text)
        self.pending_challenger_id = player.id
        self.pending_target_id = target.id
        self.pending_category = index
        self.votes = {}
        self.challenged_by.append(player.id)
        self.play_sound("game_basta/review.ogg")
        self._broadcast_personal_l(
            "basta-judge-challenge",
            lambda locale: {
                "challenger": player.name,
                "player": target.name,
                "category": Localization.get(locale, f"basta-category-{CATEGORIES[index]}"),
                "answer": self._answer_at(target, index),
            },
            buffer="game",
        )
        self.refresh_action_menus()
        return True

    def _action_vote(self, player, input_value=None, action=None):
        if not self._cast_vote(player, input_value or ""):
            user = self.get_user(player)
            if user:
                user.speak_l("basta-judge-not-available")

    def _cast_vote(self, player, value):
        if value not in ("accept", "reject"):
            return False
        if self.phase != "judging" or player.id in self.votes:
            return False
        if player not in self._eligible_voters():
            return False
        self.votes[player.id] = value
        self.broadcast_l("basta-judge-vote-cast", buffer="game", player=player.name)
        eligible = self._eligible_voters()
        if eligible and all(p.id in self.votes for p in eligible):
            self._resolve_challenge()
        else:
            self.refresh_action_menus()
        return True

    def _resolve_challenge(self):
        if self.pending_challenger_id is None:
            return
        challenger = next((p for p in self.get_active_players() if p.id == self.pending_challenger_id), None)
        target = next((p for p in self.get_active_players() if p.id == self.pending_target_id), None)
        index = self.pending_category
        reject_votes = sum(1 for v in self.votes.values() if v == "reject")
        accept_votes = sum(1 for v in self.votes.values() if v == "accept")
        rejected = reject_votes > accept_votes
        if challenger is not None and target is not None and 0 <= index < len(CATEGORIES):
            if rejected:
                self.invalidated.append(f"{target.id}:{index}")
                self.challenge_adjustments[challenger.id] = (
                    self.challenge_adjustments.get(challenger.id, 0) + CHALLENGE_BONUS
                )
                challenger.challenges_won += 1
                key = "basta-judge-rejected"
            else:
                self.challenge_adjustments[challenger.id] = (
                    self.challenge_adjustments.get(challenger.id, 0) - CHALLENGE_BONUS
                )
                key = "basta-judge-accepted"
            self._broadcast_personal_l(
                key,
                lambda locale: {
                    "challenger": challenger.name,
                    "player": target.name,
                    "category": Localization.get(locale, f"basta-category-{CATEGORIES[index]}"),
                    "answer": self._answer_at(target, index),
                    "bonus": CHALLENGE_BONUS,
                },
                buffer="game",
            )
        self.pending_challenger_id = None
        self.pending_target_id = None
        self.pending_category = -1
        self.votes = {}
        self.refresh_action_menus()

    def _action_finish_judging(self, player, input_value=None, action=None):
        host = self._host_player()
        if self.phase != "judging" or host is None or player.id != host.id:
            user = self.get_user(player)
            if user:
                user.speak_l("basta-judge-not-available")
            return
        self._finish_judging()

    def _finish_judging(self):
        if self.phase != "judging":
            return
        if self.pending_challenger_id is not None:
            self._resolve_challenge()
        self._score_and_review()

    # Game flow ---------------------------------------------------------
    def on_start(self):
        if not hasattr(self, "pending_actions"):
            self.pending_actions = {}
        for player in self.get_active_players():
            player.total_points = 0
            player.round_points = 0
            player.basta_calls = 0
            player.valid_answers = 0
            player.challenges_won = 0
        self.round = 0
        self.used_letters = []
        self.winner_ids = []
        if self.options.music:
            self.play_music(MUSIC_PATH)
        self._broadcast_personal_l(
            "basta-game-start",
            lambda locale: {
                "rounds": self.options.rounds,
                "seconds": self.options.seconds,
                "mode": self._mode_label(locale),
                "categories": self.category_count(),
                "judge": self._judge_label(locale),
                "music": self._music_label(locale),
            },
            buffer="game",
        )
        self._start_round()

    def _start_round(self):
        if self.round >= self.options.rounds:
            self._finish()
            return
        self.round += 1
        available = [letter for letter in LETTERS if letter not in self.used_letters]
        if not available:
            available = list(LETTERS)
            self.used_letters = []
        self.letter = random.choice(available)
        self.used_letters.append(self.letter)
        self.phase = "answering"
        self.ticks_left = self.options.seconds * TICKS_PER_SECOND
        self.basta_player_id = None
        self.challenged_by = []
        self.invalidated = []
        self.challenge_adjustments = {}
        self.pending_challenger_id = None
        self.pending_target_id = None
        self.pending_category = -1
        self.votes = {}
        for player in self.get_active_players():
            player.answers = [""] * len(CATEGORIES)
            player.round_points = 0
            player.pending_round = 0
            player.bot_index = 0
            player.bot_next_tick = random.randint(90, 180)
        self.play_sound("game_basta/start.ogg")
        self.broadcast_l(
            "basta-round-start",
            buffer="game",
            round=self.round,
            rounds=self.options.rounds,
            letter=self.letter,
            categories=self.category_count(),
            seconds=self.options.seconds,
        )
        self.refresh_action_menus()

    def _close_round(self, caller):
        if self.phase != "answering":
            return
        self.basta_player_id = caller.id if caller else None
        if caller is not None:
            caller.basta_calls += 1
            self.play_sound("game_basta/basta.ogg")
            self._broadcast_personal_l(
                "basta-player-called",
                lambda locale: {"player": caller.name},
                buffer="game",
            )
        else:
            self.play_sound("game_basta/time.ogg")
            self.broadcast_l("basta-time-up", buffer="game")
        if self.options.judge != "off" and any(
            valid_answer(self._answer_at(player, index), self.letter)
            for player in self.get_active_players()
            for index, _category in self.active_categories()
        ):
            self.phase = "judging"
            self.judging_ticks = JUDGING_TICKS
            self.broadcast_l(
                "basta-judge-start",
                buffer="game",
                seconds=JUDGING_TICKS // TICKS_PER_SECOND,
            )
            for player in self.get_active_players():
                for index, category in self.active_categories():
                    answer = self._answer_at(player, index).strip()
                    if answer:
                        self._broadcast_personal_l(
                            "basta-judge-answer",
                            lambda locale, category=category, player=player, answer=answer: {
                                "player": player.name,
                                "category": Localization.get(locale, f"basta-category-{category}"),
                                "answer": answer,
                            },
                            buffer="game",
                        )
            self.refresh_action_menus()
            return
        self._score_and_review()

    def _score_and_review(self):
        self.phase = "review"
        self.review_ticks = REVIEW_TICKS
        counts = {}
        for player in self.get_active_players():
            for index, _category in self.active_categories():
                if f"{player.id}:{index}" in self.invalidated:
                    continue
                answer = self._answer_at(player, index)
                if valid_answer(answer, self.letter):
                    key = (index, normalize_answer(answer))
                    counts[key] = counts.get(key, 0) + 1
        for player in self.get_active_players():
            points = self.challenge_adjustments.get(player.id, 0)
            for index, category in self.active_categories():
                answer = self._answer_at(player, index).strip()
                if not answer:
                    continue
                answer_points = 0
                if f"{player.id}:{index}" not in self.invalidated and valid_answer(answer, self.letter):
                    key = (index, normalize_answer(answer))
                    answer_points = 100 if counts.get(key, 0) == 1 else 50
                    player.valid_answers += 1
                points += answer_points
                self._broadcast_personal_l(
                    "basta-result-player",
                    lambda locale, category=category, player=player, answer=answer, answer_points=answer_points: {
                        "player": player.name,
                        "category": Localization.get(locale, f"basta-category-{category}"),
                        "answer": answer,
                        "points": answer_points,
                    },
                    buffer="game",
                )
            player.round_points = points
            player.total_points += points
            self._broadcast_personal_l(
                "basta-round-total-player",
                lambda locale, player=player: {
                    "player": player.name,
                    "points": player.round_points,
                    "total": player.total_points,
                },
                buffer="game",
            )
        for ranked in sorted(self.get_active_players(), key=lambda p: -p.total_points):
            self.broadcast_l(
                "basta-standing",
                buffer="game",
                player=ranked.name,
                points=ranked.total_points,
            )
        self.play_sound("game_basta/review.ogg")
        self.refresh_action_menus()

    def _finish(self):
        self.phase = "finished"
        if self.options.music:
            self.stop_music()
        active = self.get_active_players()
        best = max((p.total_points for p in active), default=0)
        self.winner_ids = [p.id for p in active if p.total_points == best]
        winners = [p.name for p in active if p.id in self.winner_ids]
        self.play_sound("game_basta/win.ogg")
        if len(winners) == 1:
            self.broadcast_l("basta-winner", buffer="game", player=winners[0], points=best)
        else:
            self.broadcast_l("basta-tie", buffer="game", players=", ".join(winners), points=best)
        for ranked in sorted(active, key=lambda p: -p.total_points):
            self.broadcast_l(
                "basta-standing",
                buffer="game",
                player=ranked.name,
                points=ranked.total_points,
            )
        self._broadcast_personal_l(
            "basta-final-summary",
            lambda locale: {
                "mode": self._mode_label(locale),
                "judge": self._judge_label(locale),
                "rounds": self.round,
            },
            buffer="game",
        )
        self.refresh_action_menus()
        self.finish_game(self.build_game_result())

    def on_tick(self):
        if self.phase in ("waiting", "finished"):
            return
        for player in self.get_active_players():
            pending = self.pending_actions.get(player.id, "")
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
        elif self.phase == "judging":
            self.judging_ticks -= 1
            self._bot_judge_tick()
            if self.phase == "judging" and self.judging_ticks <= 0:
                self._finish_judging()
        elif self.phase == "review":
            self.review_ticks -= 1
            if self.review_ticks <= 0:
                self._start_round()

    def _bot_tick(self):
        for player in self.get_active_players():
            if not player.is_bot or self.phase != "answering":
                continue
            player.bot_next_tick -= 1
            if player.bot_next_tick > 0:
                continue
            player.bot_next_tick = random.randint(90, 180)
            if player.bot_index < self.category_count():
                index = player.bot_index
                player.bot_index += 1
                if random.random() > 0.12:
                    while len(player.answers) < len(CATEGORIES):
                        player.answers.append("")
                    player.answers[index] = BOT_WORDS[self.letter][index]
            elif self._complete(player) and random.random() < 0.35:
                self._close_round(player)

    def _bot_judge_tick(self):
        for player in self.get_active_players():
            if not player.is_bot or self.phase != "judging":
                continue
            if self.pending_challenger_id is not None:
                if player in self._eligible_voters() and player.id not in self.votes:
                    self._cast_vote(player, "accept")
            elif player.id not in self.challenged_by and random.random() < 0.001:
                options = self._challengeable(player)
                if options:
                    self._start_challenge(player, random.choice(options))

    def bot_think(self, player):
        return None

    def build_game_result(self):
        active = self.get_active_players()
        scores = {p.name: p.total_points for p in active}
        winner = next((p for p in active if p.id in self.winner_ids), None)
        return GameResult(
            game_type=self.get_type(),
            timestamp=datetime.now().isoformat(),
            duration_ticks=self.sound_scheduler_tick,
            player_results=[PlayerResult.from_player(p) for p in active],
            custom_data={
                "winner_name": winner.name if winner and len(self.winner_ids) == 1 else None,
                "winner_ids": list(self.winner_ids),
                "winner_score": winner.total_points if winner else 0,
                "final_scores": scores,
                RATING_COMPETITORS_KEY: rating_competitors_from_scores(
                    [([p.id], p.total_points) for p in active]
                ),
                "rounds_played": self.round,
                "mode": self.options.mode,
                "judge": self.options.judge,
                "music": self.options.music,
                "player_stats": {
                    p.name: {
                        "basta_calls": p.basta_calls,
                        "valid_answers": p.valid_answers,
                        "challenges_won": p.challenges_won,
                    }
                    for p in active
                },
            },
        )

    def format_end_screen(self, result, locale):
        lines = [Localization.get(locale, "basta-final-standings")]
        stats = result.custom_data.get("player_stats", {})
        for rank, (name, score) in enumerate(
            sorted(
                result.custom_data.get("final_scores", {}).items(),
                key=lambda item: -item[1],
            ),
            1,
        ):
            lines.append(
                Localization.get(
                    locale, "basta-line-format", rank=rank, player=name, points=score
                )
            )
            player_stats = stats.get(name, {})
            lines.append(
                Localization.get(
                    locale,
                    "basta-final-stats",
                    player=name,
                    basta_calls=player_stats.get("basta_calls", 0),
                    valid_answers=player_stats.get("valid_answers", 0),
                    challenges_won=player_stats.get("challenges_won", 0),
                )
            )
        lines.append(
            Localization.get(
                locale,
                "basta-final-summary",
                mode=Localization.get(locale, f"basta-mode-{result.custom_data.get('mode', 'classic')}"),
                judge=Localization.get(locale, f"basta-judge-{result.custom_data.get('judge', 'vote')}"),
                rounds=result.custom_data.get("rounds_played", 0),
            )
        )
        lines.append(Localization.get(locale, "basta-final-menu"))
        return lines
