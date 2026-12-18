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
    words = [f"{letter}name", f"{letter}animal", f"{letter}food", f"{letter}place", f"{letter}object", f"{letter}job"]
    if prefix:
        words = [prefix + w for w in words]
    player.answers = words


def fill_distinct(game):
    cats = ["name", "animal", "food", "place", "object", "job", "color", "verb"]
    for i, player in enumerate(game.players):
        suffix = chr(97 + i)
        player.answers = [f"{game.letter}{cat}{suffix}" for cat in cats[:game.category_count()]]


def test_registered_metadata_defaults():
    assert GameRegistry.get("basta") is BastaGame
    game = BastaGame()
    assert (game.get_name(), game.get_type(), game.get_category()) == ("Basta", "basta", "misc")
    assert (game.get_min_players(), game.get_max_players()) == (2, 8)
    assert game.options.rounds == 5 and game.options.seconds == 90
    assert game.options.mode == "classic"
    assert game.options.judge == "vote"
    assert game.options.music is True


def test_validation_and_serialization():
    game = make_game(start=True, rounds=1, seconds=30)
    game.players[0].answers[0] = "Ana"
    loaded = BastaGame.from_json(game.to_json())
    assert loaded.letter == game.letter
    assert loaded.players[0].answers[0] == "Ana"
    assert json.loads(game.to_json())["phase"] == "answering"
    bad = BastaGame(options=BastaOptions(rounds=0, seconds=999, mode="nope", judge="nope"))
    keys = [e[0] if isinstance(e, tuple) else e for e in bad.prestart_validate()]
    assert "basta-error-rounds" in keys and "basta-error-seconds" in keys
    assert "basta-error-mode" in keys and "basta-error-judge" in keys


def test_modes_and_menu_actions():
    for mode, count in (("express", 4), ("classic", 6), ("expert", 8)):
        game = make_game(start=True, rounds=1, seconds=30, mode=mode)
        assert game.category_count() == count
        actions = game.create_turn_action_set(game.players[0])._actions.values()
        ids = [a.id for a in actions]
        assert f"answer_{count - 1}" in ids
        assert f"answer_{count}" not in ids
        for action_id in ("call_basta", "challenge", "vote", "finish_judging", "check_status", "scores", "rules"):
            assert action_id in ids
        assert all(a.show_in_actions_menu for a in actions)
    expert = make_game(start=True, rounds=1, seconds=30, mode="expert")
    assert expert.active_categories()[-2:] == [(6, "color"), (7, "verb")]


def test_answer_validation_and_basta_scoring():
    game = make_game(start=True, rounds=1, seconds=30, judge="off")
    p1, p2 = game.players
    game.execute_action(p1, "answer_0", input_value="Wrong")
    assert p1.answers[0] == ""
    fill(game, p1)
    p2.answers = [game.letter + x for x in ("name", "zebra", "zfood", "zplace", "zobject", "zjob")]
    p2.answers[0] = p1.answers[0]
    game.execute_action(p1, "call_basta")
    assert game.phase == "review"
    assert p1.round_points == 550
    assert p2.round_points == 550
    assert p1.total_points == 550
    assert p1.basta_calls == 1


def test_judge_vote_rejects_answer():
    game = make_game(player_count=4, start=True, rounds=1, seconds=30, judge="vote")
    p1, p2, p3, p4 = game.players
    fill_distinct(game)
    game.execute_action(p1, "call_basta")
    assert game.phase == "judging"
    game.execute_action(p1, "challenge", input_value=f"{p2.id}:0")
    game.execute_action(p3, "vote", input_value="reject")
    game.execute_action(p4, "vote", input_value="reject")
    game.execute_action(p2, "vote", input_value="accept")
    game.execute_action(p1, "finish_judging")
    assert game.phase == "review"
    assert p1.round_points == 625
    assert p2.round_points == 500
    assert p1.challenges_won == 1
    assert p2.valid_answers == 5


def test_judge_vote_accepts_answer():
    game = make_game(player_count=3, start=True, rounds=1, seconds=30, judge="vote")
    p1, p2, p3 = game.players
    fill_distinct(game)
    game.execute_action(p1, "call_basta")
    assert game.phase == "judging"
    game.execute_action(p1, "challenge", input_value=f"{p2.id}:0")
    game.execute_action(p3, "vote", input_value="accept")
    game.execute_action(p2, "vote", input_value="accept")
    game.execute_action(p1, "finish_judging")
    assert game.phase == "review"
    assert p1.round_points == 575
    assert p2.round_points == 600
    assert p1.challenges_won == 0


def test_host_judge_and_judging_timeout():
    game = make_game(player_count=3, start=True, rounds=1, seconds=30, judge="host")
    p1, p2, p3 = game.players
    fill_distinct(game)
    game.execute_action(p2, "call_basta")
    assert game.phase == "judging"
    game.execute_action(p2, "challenge", input_value=f"{p3.id}:0")
    game.execute_action(p1, "vote", input_value="reject")
    game.judging_ticks = 1
    game.on_tick()
    assert game.phase == "review"
    assert p2.round_points == 625
    assert p3.round_points == 500


def test_music_option_starts_and_stops():
    game = make_game(rounds=1, seconds=30, judge="off", music=True)
    played = []
    stopped = []
    game.play_music = lambda path: played.append(path)
    game.stop_music = lambda: stopped.append(True)
    random.seed(7)
    game.on_start()
    assert played
    fill(game, game.players[0])
    game.ticks_left = 1
    game.on_tick()
    game.review_ticks = 1
    game.on_tick()
    assert game.phase == "finished"
    assert stopped == [True]
    quiet = make_game(rounds=1, seconds=30, music=False)
    played.clear()
    quiet.play_music = lambda path: played.append(path)
    random.seed(7)
    quiet.on_start()
    assert played == []


def test_timeout_and_finish_result():
    game = make_game(start=True, rounds=1, seconds=30, judge="off")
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
    assert result.custom_data["mode"] == "classic"
    assert result.custom_data["judge"] == "off"
    assert result.custom_data["music"] is True
    assert result.custom_data["player_stats"]["Player1"]["valid_answers"] == 6
    screen = "\n".join(game.format_end_screen(result, "en"))
    assert "Basta" in screen
    assert "valid answers" in screen


def test_bots_answer_and_game_completes():
    game = make_game(player_count=3, start=True, bots=True, rounds=1, seconds=30)
    for _ in range((30 + 45 + 12) * 20 + 5):
        game.on_tick()
        if game.phase == "finished":
            break
    assert game.phase == "finished"
    assert any(p.total_points > 0 for p in game.players)


def test_normalize_accents():
    assert normalize_answer("  Óscar   Pérez ") == "oscar perez"
