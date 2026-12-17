"""Tests for Basta."""

import json
from pathlib import Path
import random

from ..games.basta.game import BastaGame, BastaOptions, normalize_answer
from ..games.registry import GameRegistry
from ..messages.localization import Localization
from ..users.bot import Bot
from ..users.test_user import MockUser

Localization.init(Path(__file__).parent.parent / "locales")


def make_game(player_count=2, start=False, bots=False, **options):
    game = BastaGame(options=BastaOptions(**options))
    game.setup_keybinds()
    for i in range(player_count):
        name = f"Player{i+1}"
        user = Bot(name, uuid=f"p{i+1}") if bots else MockUser(name, uuid=f"p{i+1}")
        game.add_player(name, user)
    game.host = "Player1"
    if start:
        random.seed(7)
        game.on_start()
    return game


def fill(game, player, prefix=None):
    letter = game.letter
    words = [f"{letter}name", f"{letter}animal", f"{letter}food",
             f"{letter}place", f"{letter}object", f"{letter}job"]
    if prefix:
        words = [prefix + w for w in words]
    player.answers = words


def test_registered_metadata_defaults():
    assert GameRegistry.get("basta") is BastaGame
    game = BastaGame()
    assert (game.get_name(), game.get_type(), game.get_category()) == ("Basta", "basta", "misc")
    assert (game.get_min_players(), game.get_max_players()) == (2, 8)
    assert game.options.rounds == 5 and game.options.seconds == 90


def test_validation_and_serialization():
    game = make_game(start=True, rounds=1, seconds=30)
    game.players[0].answers[0] = "Ana"
    loaded = BastaGame.from_json(game.to_json())
    assert loaded.letter == game.letter
    assert loaded.players[0].answers[0] == "Ana"
    assert json.loads(game.to_json())["phase"] == "answering"
    bad = BastaGame(options=BastaOptions(rounds=0, seconds=999))
    keys = [e[0] if isinstance(e, tuple) else e for e in bad.prestart_validate()]
    assert "basta-error-rounds" in keys and "basta-error-seconds" in keys


def test_answer_validation_and_basta_scoring():
    game = make_game(start=True, rounds=1, seconds=30)
    p1, p2 = game.players
    game.execute_action(p1, "answer_0", input_value="Wrong")
    assert p1.answers[0] == ""
    fill(game, p1)
    p2.answers=[game.letter+x for x in ("name","zebra","zfood","zplace","zobject","zjob")]
    p2.answers[0] = p1.answers[0]  # duplicate = 50, rest unique = 100
    game.execute_action(p1, "call_basta")
    assert game.phase == "review"
    assert p1.round_points == 550
    assert p2.round_points == 550
    assert p1.total_points == 550


def test_timeout_and_finish_result():
    game = make_game(start=True, rounds=1, seconds=30)
    fill(game, game.players[0])
    game.ticks_left = 1
    game.on_tick()
    assert game.phase == "review"
    game.review_ticks = 1
    game.on_tick()
    assert game.phase == "finished"
    result = game.build_game_result()
    assert result.custom_data["winner_ids"] == [game.players[0].id]
    assert result.custom_data["final_scores"]["Player1"] == 600


def test_bots_answer_and_game_completes():
    game = make_game(player_count=3, start=True, bots=True, rounds=1, seconds=30)
    for _ in range(30 * 20 + 12 * 20 + 5):
        game.on_tick()
        if game.phase == "finished":
            break
    assert game.phase == "finished"
    assert any(p.total_points > 0 for p in game.players)


def test_normalize_accents():
    assert normalize_answer("  Óscar   Pérez ") == "oscar perez"
