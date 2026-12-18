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
from ...game_utils.menu_management_mixin import MenuBuild
from ...game_utils.options import IntOption, MenuOption, option_field
from ...game_utils.stats_helpers import (
    RATING_COMPETITORS_KEY,
    rating_competitors_from_scores,
)
from ...messages.localization import Localization
from ...ui.keybinds import KeybindState

SOUND_MUSIC = "game_basta/music.ogg"
CATEGORIES = ("name", "animal", "food", "place", "object", "profession")
LETTERS = "ABCDEFGHILMNOPRSTUV"
TICKS_PER_SECOND = 20
REVIEW_TICKS = 12 * TICKS_PER_SECOND
# A bot judge rules on one answer per second so players can follow the
# verdicts. A human judge who does not rule for this long (or leaves)
# is replaced by the same automatic recognition a bot judge uses, so
# the round can never stall waiting for a verdict.
BOT_JUDGE_TICKS = TICKS_PER_SECOND
JUDGE_TIMEOUT_TICKS = 45 * TICKS_PER_SECOND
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
    rounds_won: int = 0
    pending_round: int = 0
    bot_next_tick: int = 0
    bot_index: int = 0


@dataclass
class BastaOptions(GameOptions):
    win_mode: str = option_field(MenuOption(
        default="rounds", choices=["rounds", "points"],
        choice_labels={"rounds": "basta-mode-rounds",
                       "points": "basta-mode-points"},
        label="basta-set-win-mode", prompt="basta-select-win-mode",
        change_msg="basta-option-changed-win-mode",
        description="basta-desc-win-mode"))
    rounds: int = option_field(IntOption(
        default=5, min_val=1, max_val=10, value_key="rounds",
        label="basta-set-rounds", prompt="basta-enter-rounds",
        change_msg="basta-option-changed-rounds",
        description="basta-desc-rounds"))
    target_points: int = option_field(IntOption(
        default=1000, min_val=100, max_val=10000, value_key="points",
        label="basta-set-target-points", prompt="basta-enter-target-points",
        change_msg="basta-option-changed-target-points",
        description="basta-desc-target-points"))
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
# Random judge: one player, chosen at random each round, sits out
    # and rules on the answers afterwards.
    judge_id: str = ""
    # Judging queue as "player_id:category_index" entries, category by
    # category, so a repeated answer comes up right after the first
    # one and the judge rules on it knowing the points will split.
    judging_queue: list[str] = field(default_factory=list)
    judging_pos: int = 0
    accepted_answers: list[str] = field(default_factory=list)
    judge_ticks: int = 0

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
        if self.options.win_mode not in ("rounds", "points"):
            errors.append(("basta-error-win-mode", {"value": self.options.win_mode}))
        if not 100 <= self.options.target_points <= 10000:
            errors.append(("basta-error-target-points", {"value": self.options.target_points, "min": 100, "max": 10000}))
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
            id="judge_current",
            label=Localization.get(locale, "basta-judge-current-action"),
            handler="_action_judge_current", is_enabled="_is_judge_enabled",
            is_hidden="_is_judge_hidden", get_label="_get_judge_label",
            show_in_actions_menu=False))
        actions.add(Action(
            id="judge_accept", label=Localization.get(locale, "basta-judge-accept"),
            handler="_action_judge_accept", is_enabled="_is_judge_enabled",
            is_hidden="_is_judge_hidden", get_label="_get_judge_label",
            show_in_actions_menu=False))
        actions.add(Action(
            id="judge_reject", label=Localization.get(locale, "basta-judge-reject"),
            handler="_action_judge_reject", is_enabled="_is_judge_enabled",
            is_hidden="_is_judge_hidden", get_label="_get_judge_label",
            show_in_actions_menu=False))
        actions.add(Action(
            id="basta_status", label=Localization.get(locale, "basta-status-action"),
            handler="_action_status", is_enabled="_is_status_enabled",
            is_hidden="_is_status_hidden", include_spectators=True,
            show_in_actions_menu=False))
        actions.add(Action(
            id="basta_time", label=Localization.get(locale, "basta-time-action"),
            handler="_action_time", is_enabled="_is_status_enabled",
            is_hidden="_is_status_hidden", include_spectators=True,
            show_in_actions_menu=False))
        return actions

    def build_menu_items(self, player, user):
        # One-column list: Up/Down move one category; Left/Right do not move.
        build = super().build_menu_items(player, user)
        return MenuBuild(items=build.items,
                         grid_kwargs={"grid_enabled": True, "grid_width": 1,
                                      "grid_height": len(build.items)})

    def setup_keybinds(self):
        super().setup_keybinds()
        self.define_keybind("b", "Basta", ["call_basta"], state=KeybindState.ACTIVE)
        # No letter keys for judging: the judge rules from the menu
        # buttons under the full question. R reads the time left.
        self.define_keybind("r", "Remaining round time", ["basta_time"],
                            state=KeybindState.ACTIVE, include_spectators=True)
        self.define_keybind("c", "Basta status", ["basta_status"],
                            state=KeybindState.ACTIVE, include_spectators=True)

    def _active(self):
        return [p for p in self.get_active_players() if isinstance(p, BastaPlayer)]

    def _judge(self):
        return next((p for p in self._active() if p.id == self.judge_id), None)

    def _is_judge(self, player):
        return bool(self.judge_id) and player.id == self.judge_id

    def _is_answer_hidden(self, player, *, action_id=None):
        # The judge sits this round out: no categories, no Basta call.
        if (self.status != "playing" or player.is_spectator
                or self._is_judge(player)):
            return Visibility.HIDDEN
        return Visibility.VISIBLE

    def _is_answer_enabled(self, player, *, action_id=None):
        if self._is_judge(player):
            return "basta-you-are-judge"
        if self.phase != "answering":
            return "basta-not-answering"
        return None

    def _is_judge_hidden(self, player, *, action_id=None):
        if (self.status != "playing" or self.phase != "judging"
                or not self._is_judge(player)):
            return Visibility.HIDDEN
        return Visibility.VISIBLE

    def _is_judge_enabled(self, player, *, action_id=None):
        if self.phase != "judging" or not self._is_judge(player):
            return "basta-not-judging"
        return None

    def _current_judging(self):
        """(player, category_index, answer) awaiting a verdict, or None."""
        if self.judging_pos >= len(self.judging_queue):
            return None
        player_id, _, index = self.judging_queue[self.judging_pos].partition(":")
        player = next((p for p in self.players if p.id == player_id), None)
        if player is None:
            return None
        index = int(index)
        return player, index, player.answers[index]

    def _get_judge_label(self, player, action_id):
        user = self.get_user(player)
        locale = user.locale if user else "en"
        current = self._current_judging()
        if current is None:
            return Localization.get(locale, "basta-judge-none")
        target, index, answer = current
        category = Localization.get(locale, f"basta-category-{CATEGORIES[index]}")
        remaining = len(self.judging_queue) - self.judging_pos
        # A repeated answer: the same normalized answer in this
        # category was already accepted, so accepting this one too
        # splits the 100 points among all of them.
        accepted_same = 0
        for entry in self.accepted_answers:
            pid, _, idx = entry.partition(":")
            if int(idx) != index:
                continue
            other = next((p for p in self.players if p.id == pid), None)
            if other and normalize_answer(other.answers[index]) == normalize_answer(answer):
                accepted_same += 1
        repeated = accepted_same > 0
        count = accepted_same + 1
        if action_id == "judge_current":
            key = "basta-judge-current-repeated" if repeated else "basta-judge-current"
        elif action_id == "judge_accept":
            key = "basta-judge-accept-repeated" if repeated else "basta-judge-accept-answer"
        else:
            key = "basta-judge-reject-answer"
        return Localization.get(locale, key, player=target, category=category,
                                answer=answer, remaining=remaining,
                                position=self.judging_pos + 1,
                                total=len(self.judging_queue),
                                count=count, points=100 // count)

    def _is_basta_enabled(self, player, *, action_id=None):
        if self._is_judge(player):
            return "basta-you-are-judge"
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
        if (self.phase != "answering" or player.is_spectator
                or self._is_judge(player)):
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
            self.request_menu_focus(player, f"answer_{index}")
            return
        # No word-bank filter while writing: the random judge rules
        # on every answer afterwards, in whatever language the table
        # is playing. Only the letter/format check above applies here.
        player.answers[index] = answer
        if user:
            key = "basta-answer-saved" if answer else "basta-answer-cleared"
            user.speak_l(key, buffer="game",
                         category=Localization.get(
                             user.locale, f"basta-category-{CATEGORIES[index]}"),
                         answer=answer,
                         completed=sum(bool(a.strip()) for a in player.answers),
                         total=len(CATEGORIES))
        # Stay on the saved category so the screen reader announces it
        # filled ("Name: Oscar"). Jumping straight to the next empty
        # category made it sound as if the answer had not registered:
        # the "saved" speech was covered by "Animal: empty".
        if all(a.strip() for a in player.answers):
            self.request_menu_focus(player, "call_basta")
        else:
            self.request_menu_focus(player, f"answer_{index}")
        # Repaint now, in this same event flush, so the saved answer is
        # already in the menu label when the player lands back on it.
        self.refresh_menus(player)

    def _valid(self, answer):
        normalized = normalize_answer(answer)
        return (len(normalized) >= 2 and normalized[0] == self.letter.casefold()
                and all(c.isalpha() or c in " -'" for c in normalized))

    def _bot_recognizes(self, answer, index):
        """How a bot judge tells a legitimate word from nonsense,
        with no dictionary: the answer must start with the round
        letter, contain a vowel, and not look like keyboard mash
        (long consonant clusters, tripled letters, xyz/asdf runs).
        A real word in the wrong category can pass a bot judge;
        only a human judge catches that."""
        if not self._valid(answer):
            return False
        normalized = normalize_answer(answer).replace("ñ", "n")
        words = normalized.split()
        if not words:
            return False
        for word in words:
            letters = [c for c in word if c.isalpha()]
            if len(letters) < 2:
                return False
            if not any(c in "aeiouy" for c in letters):
                return False
            cluster = 0
            for c in letters:
                cluster = 0 if c in "aeiouy" else cluster + 1
                if cluster >= 4:
                    return False
            if re.search(r"(.)\1\1", word):
                return False
            if any(run in word for run in
                   ("xyz", "asdf", "qwer", "zxcv", "hjkl", "123")):
                return False
        return True

    def _action_call_basta(self, player, action_id):
        if self._is_basta_enabled(player) is not None:
            return
        self._close_round(player)

    def _action_judge_current(self, player, action_id):
        self._announce_current_to_judge()

    def _action_judge_accept(self, player, action_id):
        if self._is_judge_enabled(player) is None:
            self._judge_decide(True)

    def _action_judge_reject(self, player, action_id):
        if self._is_judge_enabled(player) is None:
            self._judge_decide(False)

    def _announce_current_to_judge(self):
        judge = self._judge()
        current = self._current_judging()
        if judge is None or current is None:
            return
        user = self.get_user(judge)
        if not user:
            return
        # Announce the full professional question, exactly as the
        # focused menu row reads it, including the repeated-answer
        # points-split warning when it applies.
        user.speak(self._get_judge_label(judge, "judge_current"),
                   buffer="game")
        # Land on the question itself: the focused row asks whether
        # the answer is valid in its category, and the Accept and
        # Reject buttons are the next two rows (Down, then Enter).
        # There are no A/R judging keys.
        self.request_menu_focus(judge, "judge_current")
        self.refresh_menus(judge)

    def _judge_decide(self, accept, automatic=False):
        """Rule on the current answer and move to the next one.

        Accepting a repeated answer is allowed: scoring splits the
        100 points among everyone whose same answer was accepted
        (first alone 100, two accepted 50 each, three 33 each...).
        """
        current = self._current_judging()
        if current is None or self.phase != "judging":
            return
        target, index, answer = current
        if accept:
            self.accepted_answers.append(self.judging_queue[self.judging_pos])
        self.judging_pos += 1
        self.judge_ticks = 0
        self.play_sound("game_basta/points.ogg" if accept
                        else "game_basta/error.ogg")
        self.broadcast_personal_l(
            target,
            "basta-judge-accepted-you" if accept else "basta-judge-rejected-you",
            "basta-judge-accepted" if accept else "basta-judge-rejected",
            buffer="game",
            category=lambda locale, c=CATEGORIES[index]: Localization.get(
                locale, f"basta-category-{c}"),
            answer=answer)
        if self.judging_pos >= len(self.judging_queue):
            self._finish_judging()
        else:
            self._announce_current_to_judge()
        self.refresh_menus()

    def _finish_judging(self):
        self.phase = "review"
        self.review_ticks = REVIEW_TICKS
        self.broadcast_l("basta-judging-done", buffer="game")
        self._score_round()
        self.refresh_menus()

    def _action_time(self, player, action_id):
        user = self.get_user(player)
        if not user:
            return
        if self.phase == "answering":
            seconds = max(0, (self.ticks_left + TICKS_PER_SECOND - 1)
                          // TICKS_PER_SECOND)
            user.speak_l("basta-time-remaining", buffer="game",
                         seconds=seconds)
        else:
            user.speak_l(
                "basta-time-not-answering", buffer="game",
                phase=lambda locale: Localization.get(
                    locale, f"basta-phase-{self.phase}"))

    def _action_status(self, player, action_id):
        user = self.get_user(player)
        if not user:
            return
        seconds = max(0, (self.ticks_left + TICKS_PER_SECOND - 1) // TICKS_PER_SECOND)
        phase = lambda locale: Localization.get(locale, f"basta-phase-{self.phase}")
        if self.options.win_mode == "points":
            user.speak_l("basta-status-points", buffer="game", round=self.round,
                         target=self.options.target_points,
                         letter=self.letter or "?", seconds=seconds, phase=phase)
            standing = sorted(self._active(), key=lambda x: -x.total_points)
        else:
            user.speak_l("basta-status", buffer="game", round=self.round,
                         rounds=self.options.rounds, letter=self.letter or "?",
                         seconds=seconds, phase=phase)
            standing = sorted(self._active(),
                              key=lambda x: (-x.rounds_won, -x.total_points))
        judge = self._judge()
        if judge is not None:
            user.speak_l("basta-status-judge", buffer="game", player=judge)
        for p in standing:
            if self.options.win_mode == "points":
                user.speak_l("basta-standing", buffer="game", player=p,
                             points=p.total_points)
            else:
                user.speak_l("basta-standing-rounds", buffer="game", player=p,
                             rounds_won=p.rounds_won, points=p.total_points)

    def on_start(self):
        self.status = "playing"
        self._sync_table_status()
        self.game_active = True
        self.round = 0
        self.judge_id = ""
        self.judging_queue = []
        self.judging_pos = 0
        self.accepted_answers = []
        self.used_letters = []
        self.winner_ids = []
        active = self._active()
        self._setup_team_manager_for_start("individual", active)
        self._team_manager.reset_all_scores()
        self.set_turn_players(active)
        for player in self.players:
            player.total_points = 0
            player.round_points = 0
            player.rounds_won = 0
            player.answers = [""] * len(CATEGORIES)
        if self.options.win_mode == "points":
            self.broadcast_l("basta-game-start-points", buffer="game",
                             target=self.options.target_points,
                             seconds=self.options.seconds)
        else:
            self.broadcast_l("basta-game-start", buffer="game",
                             rounds=self.options.rounds,
                             seconds=self.options.seconds)
        # Background music loops under the whole game, like the other
        # games; players adjust it with their music volume setting.
        self.play_music(SOUND_MUSIC)
        self._start_round()

    def _start_round(self):
        if self.options.win_mode == "points":
            # Play rounds until somebody reaches the points limit with a
            # unique lead. A tie at or above the limit plays another round.
            totals = sorted((p.total_points for p in self._active()),
                            reverse=True)
            if totals and totals[0] >= self.options.target_points and (
                    len(totals) == 1 or totals[0] > totals[1]):
                self._finish()
                return
        elif self.round >= self.options.rounds:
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
        self.judging_queue = []
        self.judging_pos = 0
        self.accepted_answers = []
        self.judge_ticks = 0
        # The judge is chosen at random each round and does not answer
        # it; afterwards the judge accepts or rejects each answer. The
        # previous judge is left out of the draw when possible so the
        # same player does not judge twice in a row.
        active = self._active()
        candidates = [p for p in active if p.id != self.judge_id] or active
        judge = random.choice(candidates) if candidates else None
        self.judge_id = judge.id if judge else ""
        for player in self.players:
            player.answers = [""] * len(CATEGORIES)
            player.round_points = 0
            player.pending_round = 0
            player.bot_index = 0
            player.bot_next_tick = random.randint(100, 220)
        self.play_sound("game_basta/letter.ogg")
        if self.options.win_mode == "points":
            self.broadcast_l("basta-round-start-points", buffer="game",
                             round=self.round, target=self.options.target_points,
                             letter=self.letter, seconds=self.options.seconds)
        else:
            self.broadcast_l("basta-round-start", buffer="game", round=self.round,
                             rounds=self.options.rounds, letter=self.letter,
                             seconds=self.options.seconds)
        if judge is not None:
            self.broadcast_personal_l(judge, "basta-you-are-judge-round",
                                      "basta-judge-round", buffer="game")
            self.play_sound("game_basta/turn.ogg")
        self.refresh_menus()

    def _close_round(self, caller=None):
        if self.phase != "answering":
            return
        self.basta_player_id = caller.id if caller else ""
        self.play_sound("game_basta/basta.ogg")
        if caller:
            self.broadcast_personal_l(caller, "basta-you-called", "basta-player-called",
                                      buffer="game")
        else:
            self.broadcast_l("basta-time-up", buffer="game")
        # Category by category: the judge rules on every non-empty
        # answer from the players who answered (never their own).
        self.judging_queue = [
            f"{player.id}:{index}"
            for index in range(len(CATEGORIES))
            for player in self._active()
            if not self._is_judge(player) and player.answers[index].strip()
        ]
        self.judging_pos = 0
        self.accepted_answers = []
        self.judge_ticks = 0
        if not self.judging_queue:
            self._finish_judging()
            return
        self.phase = "judging"
        judge = self._judge()
        if judge is not None:
            self.broadcast_personal_l(
                judge, "basta-judging-start-you", "basta-judging-start",
                buffer="game", count=len(self.judging_queue))
        self._announce_current_to_judge()
        self.refresh_menus()

    def _score_round(self):
        active = self._active()
        accepted = set(self.accepted_answers)
        for index, category in enumerate(CATEGORIES):
            counts = {}
            for player in active:
                answer = player.answers[index]
                if answer and f"{player.id}:{index}" in accepted:
                    key = normalize_answer(answer)
                    counts[key] = counts.get(key, 0) + 1
            for player in active:
                answer = player.answers[index]
                points = 0
                if answer and f"{player.id}:{index}" in accepted:
                    # Repeated answers split the 100 points equally in
                    # whole points; any remainder is discarded
                    # (2 players: 50 each, 3: 33 each, 4: 25 each).
                    points = 100 // counts[normalize_answer(answer)]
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
        best_round = max((p.round_points for p in active), default=0)
        round_winners = [p for p in active
                         if best_round > 0 and p.round_points == best_round
                         and not self._is_judge(p)]
        for p in round_winners:
            p.rounds_won += 1
        if round_winners:
            self.broadcast_l("basta-round-winners", buffer="game",
                             winners=", ".join(p.name for p in round_winners),
                             points=best_round)
        self.play_sound("game_basta/points.ogg")

    def _finish(self):
        if self.status != "playing":
            return
        self.phase = "finished"
        active = self._active()
        self.play_sound("game_basta/victory.ogg")
        if self.options.win_mode == "rounds":
            # Most rounds won wins; total points only break a tie in
            # rounds won.
            best_rounds = max((p.rounds_won for p in active), default=0)
            candidates = [p for p in active if p.rounds_won == best_rounds]
            best_points = max((p.total_points for p in candidates), default=0)
            winners = [p for p in candidates if p.total_points == best_points]
            self.winner_ids = [p.id for p in winners]
            if len(winners) == 1:
                self.broadcast_personal_l(
                    winners[0], "basta-you-win-rounds", "basta-winner-rounds",
                    buffer="game", rounds_won=best_rounds, points=best_points)
            else:
                self.broadcast_l("basta-tie-rounds", buffer="game",
                                 winners=", ".join(p.name for p in winners),
                                 rounds_won=best_rounds, points=best_points)
        else:
            best = max((p.total_points for p in active), default=0)
            winners = [p for p in active if p.total_points == best]
            self.winner_ids = [p.id for p in winners]
            if len(winners) == 1:
                self.broadcast_personal_l(winners[0], "basta-you-win",
                                          "basta-winner", buffer="game",
                                          points=best)
            else:
                self.broadcast_l("basta-tie", buffer="game",
                                 winners=", ".join(p.name for p in winners),
                                 points=best)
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
        elif self.phase == "judging":
            self._judge_tick()
        elif self.phase == "review":
            self.review_ticks -= 1
            if self.review_ticks <= 0:
                self._start_round()

    def _judge_tick(self):
        current = self._current_judging()
        if current is None:
            self._finish_judging()
            return
        judge = self._judge()
        self.judge_ticks += 1
        target, index, answer = current
        if judge is not None and judge.is_bot:
            # A bot judge recognizes legitimate words with the plausibility check and rejects nonsense words.
            if self.judge_ticks >= BOT_JUDGE_TICKS:
                self._judge_decide(self._bot_recognizes(answer, index),
                                   automatic=True)
        elif judge is None or self.judge_ticks >= JUDGE_TIMEOUT_TICKS:
            # Judge left, or did not rule in time: automatic ruling so
            # the round never stalls.
            self.broadcast_l("basta-judge-auto", buffer="game")
            self._judge_decide(self._bot_recognizes(answer, index),
                               automatic=True)

    def _bot_tick(self):
        for player in self._active():
            if (not player.is_bot or self.phase != "answering"
                    or self._is_judge(player)):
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
                "winner_score": (winner.rounds_won
                                 if winner and self.options.win_mode == "rounds"
                                 else winner.total_points if winner else 0),
                "final_scores": scores,
                "rounds_won": {p.name: p.rounds_won for p in active},
                "win_mode": self.options.win_mode,
                "target_points": self.options.target_points,
                RATING_COMPETITORS_KEY: rating_competitors_from_scores(
                    ([p.id], p.rounds_won * 100000 + p.total_points
                     if self.options.win_mode == "rounds" else p.total_points)
                    for p in active),
                "rounds_played": self.round,
            })

    def format_end_screen(self, result, locale):
        lines = [Localization.get(locale, "game-final-scores")]
        scores = result.custom_data.get("final_scores", {})
        rounds_won = result.custom_data.get("rounds_won", {})
        if result.custom_data.get("win_mode") == "rounds":
            ordered = sorted(scores.items(),
                             key=lambda item: (-rounds_won.get(item[0], 0),
                                               -item[1]))
            for rank, (name, score) in enumerate(ordered, 1):
                lines.append(Localization.get(
                    locale, "basta-line-format-rounds", rank=rank, player=name,
                    rounds_won=rounds_won.get(name, 0), points=score))
        else:
            for rank, (name, score) in enumerate(
                    sorted(scores.items(), key=lambda item: -item[1]), 1):
                lines.append(Localization.get(locale, "basta-line-format",
                                              rank=rank, player=name,
                                              points=score))
        return lines
