"""Tests for Basta."""

import json
from pathlib import Path
import random

from ..games.basta.game import BOT_WORDS, BastaGame, BastaOptions, normalize_answer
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


def judge_all(game, accept=True):
    """Rule on every queued answer as the judge."""
    judge = game._judge()
    action = "judge_accept" if accept else "judge_reject"
    while game.phase == "judging":
        game.execute_action(judge, action)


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
    game = make_game(player_count=3, start=True, rounds=1, seconds=30)
    p1, p2, p3 = game.players
    game.judge_id = p3.id  # judge sits out, p1/p2 answer
    game.execute_action(p1, "answer_0", input_value="Wrong")
    assert p1.answers[0] == ""
    fill(game, p1)
    p2.answers=[game.letter+x for x in ("name","zebra","zfood","zplace","zobject","zjob")]
    p2.answers[0] = p1.answers[0]  # duplicate = 50, rest unique = 100
    game.execute_action(p1, "call_basta")
    assert game.phase == "judging"
    judge_all(game)
    assert game.phase == "review"
    assert p1.round_points == 550
    assert p2.round_points == 550
    assert p3.round_points == 0  # judge does not play this round
    assert p1.total_points == 550


def test_timeout_and_finish_result():
    game = make_game(start=True, rounds=1, seconds=30)
    answerer = next(p for p in game.players if p.id != game.judge_id)
    fill(game, answerer)
    game.ticks_left = 1
    game.on_tick()
    assert game.phase == "judging"
    judge_all(game)
    assert game.phase == "review"
    game.review_ticks = 1
    game.on_tick()
    assert game.phase == "finished"
    result = game.build_game_result()
    assert result.custom_data["winner_ids"] == [answerer.id]
    assert result.custom_data["final_scores"][answerer.name] == 600


def test_bots_answer_and_game_completes():
    game = make_game(player_count=3, start=True, bots=True, rounds=1, seconds=30)
    for _ in range(30 * 20 + 30 * 20 + 12 * 20 + 5):
        game.on_tick()
        if game.phase == "finished":
            break
    assert game.phase == "finished"
    assert any(p.total_points > 0 for p in game.players)


def test_normalize_accents():
    assert normalize_answer("  Óscar   Pérez ") == "oscar perez"

def test_categories_are_one_column_list_and_answer_updates_immediately():
    game = make_game(start=True, rounds=1, seconds=30)
    player = game.players[0]
    game.judge_id = game.players[1].id
    user = game.get_user(player)
    game.refresh_menus(player)
    game.flush_menus()
    menu = user.menus["turn_menu"]
    assert menu["grid_enabled"] is True
    assert menu["grid_width"] == 1
    # 6 categories + call Basta + status + remaining time: the screen reader announces
    # the menu position itself (e.g. "2 of 8"), so labels must not
    # carry their own "2 of 6" count or it is announced twice.
    assert len(menu["items"]) == 9  # + remaining-time row (R)
    assert menu["items"][0].text == f"Name with {game.letter}: empty"
    assert menu["items"][1].text == f"Animal with {game.letter}: empty"
    assert "of 6" not in menu["items"][1].text
    answer = BOT_WORDS[game.letter][0]  # real name
    game.execute_action(player, "answer_0", input_value=answer)
    game.flush_menus()
    menu = user.menus["turn_menu"]
    assert player.answers[0] == answer
    assert answer in menu["items"][0].text
    assert menu["selection_id"] == "answer_0"  # stays on saved category
    assert any("1 of 6 completed" in m.data.get("text", "") for m in user.messages)


def test_repeated_answers_split_whole_points():
    # 3 answerers repeat one answer (4th player judges):
    # 100 // 3 = 33 each, remainder discarded.
    game = make_game(player_count=4, start=True, rounds=1, seconds=30)
    game.judge_id = game.players[3].id
    for p in game.players[:3]:
        fill(game, p)
    game.execute_action(game.players[0], "call_basta")
    judge_all(game)
    for p in game.players[:3]:
        assert p.round_points == 6 * 33
    assert game.players[3].round_points == 0
    # 4 answerers: 25 each.
    game = make_game(player_count=5, start=True, rounds=1, seconds=30)
    game.judge_id = game.players[4].id
    for p in game.players[:4]:
        fill(game, p)
    game.execute_action(game.players[0], "call_basta")
    judge_all(game)
    for p in game.players[:4]:
        assert p.round_points == 6 * 25


def _play_round(game, answers_list):
    # Last player judges every round in these scoring tests.
    game.judge_id = game.players[-1].id
    for player, answers in zip(game.players, answers_list):
        player.answers = answers
    game._close_round(None)
    judge_all(game)
    game.review_ticks = 1
    game.on_tick()


def test_rounds_mode_winner_is_most_rounds_won():
    game = make_game(player_count=3, start=True, rounds=3, seconds=30)
    p1, p2, _judge = game.players
    # Round 1 and 2: p1 wins narrowly (one unique answer each).
    for _ in range(2):
        letter = game.letter
        _play_round(game, [[f"{letter}name"] + [""] * 5, [""] * 6, [""] * 6])
    # Round 3: p2 wins big, ending with more total points than p1.
    fill(game, p2)
    _play_round(game, [[""] * 6, p2.answers, [""] * 6])
    assert game.phase == "finished"
    assert p1.rounds_won == 2 and p2.rounds_won == 1
    assert p2.total_points > p1.total_points
    assert game.winner_ids == [p1.id]
    result = game.build_game_result()
    assert result.custom_data["win_mode"] == "rounds"
    assert result.custom_data["rounds_won"]["Player1"] == 2
    assert result.custom_data["rounds_won"]["Player2"] == 1


def test_points_mode_plays_until_limit_and_tie_continues():
    game = make_game(player_count=3, start=True, win_mode="points",
                     target_points=600, rounds=1, seconds=30)
    p1, p2, _judge = game.players
    # Both reach exactly 600: tie at the limit, another round starts
    # even though rounds=1 (rounds option does not cap points mode).
    fill(game, p1)
    p2.answers = [game.letter + x for x in
                  ("zname", "zanimal", "zfood", "zplace", "zobject", "zjob")]
    _play_round(game, [p1.answers, p2.answers, [""] * 6])
    assert game.phase == "answering" and game.round == 2
    # p1 scores alone and takes a unique lead past the limit.
    _play_round(game, [[f"{game.letter}name"] + [""] * 5, [""] * 6, [""] * 6])
    assert game.phase == "finished"
    assert game.winner_ids == [p1.id]
    assert p1.total_points == 700


def test_mode_defaults_and_validation():
    game = BastaGame()
    assert game.options.win_mode == "rounds"
    assert game.options.target_points == 1000
    bad = BastaGame(options=BastaOptions(win_mode="nope", target_points=5))
    keys = [e[0] if isinstance(e, tuple) else e for e in bad.prestart_validate()]
    assert "basta-error-win-mode" in keys
    assert "basta-error-target-points" in keys
    loaded = BastaGame.from_json(
        make_game(start=True, win_mode="points", target_points=2500).to_json())
    assert loaded.options.win_mode == "points"
    assert loaded.options.target_points == 2500


def test_background_music_starts_with_game():
    game = make_game(start=True, rounds=1, seconds=30)
    user = game.get_user(game.players[0])
    assert any(
        "game_basta/music.ogg" in str(message.data)
        for message in user.messages
    ), [(m.type, m.data) for m in user.messages]
    # Looping music is replayable state, so a reconnecting player
    # rejoins the loop instead of hearing silence.
    assert any(
        state.kind == "music" and state.asset == "game_basta/music.ogg"
        and state.loop
        for state in game.active_audio.values()
    )


def test_no_dictionary_judge_decides_and_repeated_splits():
    # No dictionary filter while writing: an invented word is saved,
    # and the judge rejects it. A repeated accepted answer splits.
    game = make_game(player_count=4, start=True, rounds=1, seconds=30)
    game.letter = "M"
    p1, p2, p3, judge = game.players
    game.judge_id = judge.id
    game.execute_action(p1, "answer_0", input_value="María")
    game.execute_action(p2, "answer_0", input_value="María")
    game.execute_action(p3, "answer_0", input_value="Mxyzabc")
    assert p3.answers[0] == "Mxyzabc"  # saved; judge will rule
    game._close_round(None)
    assert game.phase == "judging"
    # Category by category: name answers come up together.
    game.execute_action(judge, "judge_accept")   # María, first: alone 100
    game.execute_action(judge, "judge_accept")   # María repeated: now 50/50
    game.execute_action(judge, "judge_reject")   # invented word: 0
    assert game.phase == "review"
    assert p1.round_points == 50 and p2.round_points == 50
    assert p3.round_points == 0 and judge.round_points == 0


def test_random_judge_does_not_play_and_changes_each_round():
    game = make_game(player_count=3, start=True, rounds=3, seconds=30)
    judges = []
    for _ in range(3):
        judge = game._judge()
        judges.append(judge.id)
        # Judge cannot answer or call Basta this round.
        game.execute_action(judge, "answer_0",
                            input_value=BOT_WORDS[game.letter][0])
        assert judge.answers[0] == ""
        fill(game, judge)
        game.execute_action(judge, "call_basta")
        assert game.phase == "answering"
        judge.answers = [""] * 6
        game._close_round(None)
        judge_all(game)
        game.review_ticks = 1
        game.on_tick()
    assert game.phase == "finished"
    # Random each round, never the same judge twice in a row.
    assert judges[0] != judges[1] and judges[1] != judges[2]


def test_bot_judge_recognizes_legitimate_and_rejects_nonsense():
    game = make_game(player_count=3, start=True, bots=True, rounds=1,
                     seconds=30)
    game.letter = "M"
    p1, p2, judge = game.players
    game.judge_id = judge.id
    assert judge.is_bot
    p1.answers[0] = "María"      # legitimate
    p1.answers[1] = "Mxyzabc"    # nonsense
    p2.answers[0] = "Miguel"     # legitimate
    game._close_round(None)
    assert game.phase == "judging"
    for _ in range(20 * 10):
        game.on_tick()
        if game.phase == "review":
            break
    assert game.phase == "review"
    assert p1.round_points == 100  # María accepted, nonsense rejected
    assert p2.round_points == 100
    assert game._bot_recognizes("mesa", 1)  # real word; wrong category
    # is a human judge's call, a bot judge cannot know categories
    assert not game._bot_recognizes("Mxyzabc", 0)
    assert not game._bot_recognizes("Mmmm", 0)


def test_answer_updates_menu_instantly_on_editbox_submit():
    game = make_game(start=True, rounds=1, seconds=30)
    game.letter = "M"
    player = game.players[0]
    game.judge_id = game.players[1].id
    user = game.get_user(player)
    game.refresh_menus(player)
    game.flush_menus()
    assert "empty" in user.menus["turn_menu"]["items"][0].text
    # Full client flow: select category, type in editbox, press Enter.
    game.handle_event(player, {"type": "menu", "menu_id": "turn_menu",
                               "selection_id": "answer_0"})
    game.handle_event(player, {"type": "editbox",
                               "input_id": "action_input_editbox",
                               "text": "María"})
    # Same event flush: label already shows the saved answer, focus
    # stays on it, and the saved announcement names the category.
    menu = user.menus["turn_menu"]
    assert "María" in menu["items"][0].text
    assert menu["selection_id"] == "answer_0"
    assert any("Saved Name: María" in m.data.get("text", "")
               for m in user.messages)


def test_judge_menu_question_buttons_and_r_is_time():
    game = make_game(player_count=3, start=True, rounds=1, seconds=30)
    game.letter = "M"
    p1, p2, judge = game.players
    game.judge_id = judge.id
    # R during answering reads the remaining round time, for anyone.
    game.ticks_left = 25 * 20
    game.handle_event(p1, {"type": "keybind", "key": "r"})
    assert any("25 seconds remain" in m.data.get("text", "")
               for m in game.get_user(p1).messages)
    p1.answers[0] = "María"
    p2.answers[0] = "María"  # repeated: split warning on the second
    game._close_round(None)
    assert game.phase == "judging"
    user = game.get_user(judge)
    game.flush_menus()
    menu = user.menus["turn_menu"]
    texts = [item.text for item in menu["items"]]
    # First row is the full professional question, focused; below it
    # the Accept/Reject buttons. No A/R judging keys anywhere.
    assert menu["selection_id"] == "judge_current"
    assert "Do you accept" in texts[0] and "María" in texts[0]
    assert "valid word or phrase" in texts[0] and "Name" in texts[0]
    assert "Press A" not in texts[0] and "R to reject" not in texts[0]
    assert any(t.startswith("Accept") and "María" in t for t in texts)
    assert any(t.startswith("Reject") and "María" in t for t in texts)
    assert not any("with A" in t or "with R" in t for t in texts)
    assert any("Do you accept" in m.data.get("text", "")
               for m in user.messages)
    # A does nothing now; R only reads time (no longer answering).
    game.handle_event(judge, {"type": "keybind", "key": "a"})
    assert game.phase == "judging" and game.judging_pos == 0
    game.handle_event(judge, {"type": "keybind", "key": "r"})
    assert game.phase == "judging" and game.judging_pos == 0
    # Accept from the menu button; next is the repeated answer and
    # the question warns the points will split 50/50.
    game.execute_action(judge, "judge_accept")
    game.flush_menus()
    menu = user.menus["turn_menu"]
    assert menu["selection_id"] == "judge_current"
    assert "repeated answer" in menu["items"][0].text
    assert "split among 2 players" in menu["items"][0].text
    assert "50 points" in menu["items"][0].text
    assert any("split among 2 players" in t
               for t in [i.text for i in menu["items"]])
    # Reject button works too.
    game.execute_action(judge, "judge_reject")
    assert game.phase == "review"
    assert p1.round_points == 100 and p2.round_points == 0
