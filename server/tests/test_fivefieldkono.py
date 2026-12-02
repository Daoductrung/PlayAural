"""Tests for Five Field Kono."""

from pathlib import Path

from ..games.fivefieldkono.state import (
    NUM_CELLS,
    PIECES_PER_PLAYER,
    START_CELLS,
    TARGET_CELLS,
    build_initial_state,
    cell_index,
    cell_rowcol,
    opponent_num,
    player_piece_cells,
)
from ..messages.localization import Localization

_locales_dir = Path(__file__).parent.parent / "locales"
Localization.init(_locales_dir)


def test_start_cells_are_correct():
    assert START_CELLS[1] == frozenset({0, 1, 2, 3, 4, 5, 9})
    assert START_CELLS[2] == frozenset({20, 21, 22, 23, 24, 15, 19})


def test_targets_are_opponent_start_cells():
    assert TARGET_CELLS[1] == START_CELLS[2]
    assert TARGET_CELLS[2] == START_CELLS[1]


def test_parity_matches_between_start_and_target():
    # Diagonal moves preserve (row+col) parity; each side must have matching
    # even/odd counts so every piece can reach a target on its own diagonal.
    def parity_counts(cells):
        even = sum(1 for c in cells if (c // 5 + c % 5) % 2 == 0)
        return even, len(cells) - even
    assert parity_counts(START_CELLS[1]) == parity_counts(TARGET_CELLS[1])
    assert parity_counts(START_CELLS[2]) == parity_counts(TARGET_CELLS[2])


def test_initial_state_places_seven_pieces_each():
    state = build_initial_state("p1", "p2")
    assert len(state.board) == NUM_CELLS
    p1 = player_piece_cells(state, "p1")
    p2 = player_piece_cells(state, "p2")
    assert p1 == START_CELLS[1]
    assert p2 == START_CELLS[2]
    assert len(p1) == PIECES_PER_PLAYER
    assert len(p2) == PIECES_PER_PLAYER


def test_cell_index_roundtrip_and_opponent():
    assert cell_index(1, 4) == 9
    assert cell_rowcol(9) == (1, 4)
    assert opponent_num(1) == 2 and opponent_num(2) == 1


# ----------------------------------------------------------------------------
# Task 2: moves
# ----------------------------------------------------------------------------

from ..games.fivefieldkono.moves import (  # noqa: E402
    Move,
    apply_move,
    generate_legal_moves,
    has_any_legal_move,
    is_winner,
    legal_destinations,
)
from ..games.fivefieldkono.state import (  # noqa: E402
    FiveFieldKonoState,
    Piece,
)


def _empty_state():
    return FiveFieldKonoState(board=[None] * 25, current_player_num=1)


def test_all_four_diagonals_for_p1():
    # Culin, Korean Games (1895), p. 102: pieces move "either backward or
    # forward, diagonally".
    state = _empty_state()
    src = cell_index(2, 2)  # C3, index 12
    state.board[src] = Piece(owner_id="p1", owner_num=1)
    dests = set(legal_destinations(state.board, src, 1))
    assert dests == {
        cell_index(1, 1), cell_index(1, 3), cell_index(3, 1), cell_index(3, 3)
    }


def test_all_four_diagonals_for_p2():
    state = _empty_state()
    src = cell_index(2, 2)
    state.board[src] = Piece(owner_id="p2", owner_num=2)
    dests = set(legal_destinations(state.board, src, 2))
    assert dests == {
        cell_index(1, 1), cell_index(1, 3), cell_index(3, 1), cell_index(3, 3)
    }


def test_no_orthogonal_or_jump_moves():
    state = _empty_state()
    src = cell_index(2, 2)
    state.board[src] = Piece(owner_id="p1", owner_num=1)
    for idx in (cell_index(1, 1), cell_index(1, 3), cell_index(3, 1)):
        state.board[idx] = Piece(owner_id="p2", owner_num=2)
    # Only the one empty diagonal remains; no jump to (0,0) etc.
    assert legal_destinations(state.board, src, 1) == [cell_index(3, 3)]


def test_blocked_destination_is_illegal():
    state = _empty_state()
    src = cell_index(2, 2)
    state.board[src] = Piece(owner_id="p1", owner_num=1)
    state.board[cell_index(1, 1)] = Piece(owner_id="p1", owner_num=1)  # own blocks
    state.board[cell_index(1, 3)] = Piece(owner_id="p1", owner_num=1)
    state.board[cell_index(3, 1)] = Piece(owner_id="p2", owner_num=2)  # opp blocks
    state.board[cell_index(3, 3)] = Piece(owner_id="p2", owner_num=2)
    assert legal_destinations(state.board, src, 1) == []


def test_edge_column_has_two_diagonals():
    state = _empty_state()
    src = cell_index(2, 0)  # A3, col 0 -> (1,1) and (3,1)
    state.board[src] = Piece(owner_id="p1", owner_num=1)
    assert set(legal_destinations(state.board, src, 1)) == {
        cell_index(1, 1), cell_index(3, 1)
    }


def test_corner_has_one_diagonal():
    state = _empty_state()
    src = cell_index(4, 4)
    state.board[src] = Piece(owner_id="p1", owner_num=1)
    assert legal_destinations(state.board, src, 1) == [cell_index(3, 3)]


def test_apply_move_moves_piece():
    state = _empty_state()
    src = cell_index(2, 2)
    dst = cell_index(3, 3)
    state.board[src] = Piece(owner_id="p1", owner_num=1)
    apply_move(state, Move(source=src, destination=dst))
    assert state.board[src] is None
    assert state.board[dst].owner_id == "p1"


def test_win_when_all_pieces_on_targets():
    state = _empty_state()
    for idx in TARGET_CELLS[1]:
        state.board[idx] = Piece(owner_id="p1", owner_num=1)
    assert is_winner(state, 1) is True


def _corner_trap(state, own_id, own_num, opp_id, opp_num):
    """Own piece in corner A1, its only diagonal B2 held by the opponent."""
    state.board[cell_index(0, 0)] = Piece(owner_id=own_id, owner_num=own_num)
    state.board[cell_index(1, 1)] = Piece(owner_id=opp_id, owner_num=opp_num)


def test_stuck_player_has_no_moves():
    state = _empty_state()
    _corner_trap(state, "p1", 1, "p2", 2)
    assert has_any_legal_move(state, 1) is False
    assert has_any_legal_move(state, 2) is True


def test_generate_legal_moves_from_initial_state():
    state = build_initial_state("p1", "p2")
    p1_moves = generate_legal_moves(state, 1)
    # Row-1 has empty gaps at 6,7,8, so every P1 start piece has at least one
    # empty forward diagonal at the opening.
    assert {m.source for m in p1_moves} == set(START_CELLS[1])
    # Player 2 mirrors: every P2 start piece can also move at the opening.
    assert {m.source for m in generate_legal_moves(state, 2)} == set(START_CELLS[2])


# ----------------------------------------------------------------------------
# Task 3: game skeleton, registration, rendering
# ----------------------------------------------------------------------------

from ..games import GameRegistry  # noqa: E402
from ..games.fivefieldkono.game import (  # noqa: E402
    FiveFieldKonoGame,
    FiveFieldKonoOptions,
)
from ..users.test_user import MockUser  # noqa: E402


def make_kono(*, start: bool = False, player_count: int = 2) -> FiveFieldKonoGame:
    game = FiveFieldKonoGame(options=FiveFieldKonoOptions())
    game.setup_keybinds()
    for index in range(player_count):
        name = f"Player{index + 1}"
        game.add_player(name, MockUser(name, uuid=f"p{index + 1}"))
    game.host = "Player1"
    if start:
        game.on_start()
    return game


def test_game_is_registered():
    assert GameRegistry.get("fivefieldkono") is FiveFieldKonoGame


def test_metadata():
    assert FiveFieldKonoGame.get_type() == "fivefieldkono"
    assert FiveFieldKonoGame.get_category() == "board"
    assert FiveFieldKonoGame.get_min_players() == 2
    assert FiveFieldKonoGame.get_max_players() == 2


def test_on_start_sets_up_board_and_grid():
    game = make_kono(start=True)
    assert game.status == "playing"
    assert game.grid_rows == 5 and game.grid_cols == 5
    assert sum(1 for c in game.state.board if c is not None) == 14
    assert game.current_player is not None


def test_game_name_localized():
    assert Localization.get("en", "game-name-fivefieldkono") == "Five Field Kono"


def test_cell_label_reads_coordinate():
    game = make_kono(start=True)
    p1 = game._get_player_by_num(1)
    label = game.get_cell_label(0, 0, p1, "en")
    assert "A1" in label


# ----------------------------------------------------------------------------
# Task 4: turn interaction
# ----------------------------------------------------------------------------


def test_two_step_select_then_move():
    game = make_kono(start=True)
    p = game._get_player_by_num(game.state.current_player_num)
    move = generate_legal_moves(game.state, p.player_num)[0]
    sr, sc = divmod(move.source, 5)
    dr, dc = divmod(move.destination, 5)

    game.on_grid_select(p, sr, sc)          # select piece
    assert game.selected_square.get(p.id) == move.source
    game.on_grid_select(p, dr, dc)          # move
    game.flush_menus()
    assert game.state.board[move.destination] is not None
    assert game.state.board[move.source] is None
    assert p.id not in game.selected_square
    assert game.state.current_player_num != p.player_num


def test_reselecting_same_square_deselects():
    game = make_kono(start=True)
    p = game._get_player_by_num(game.state.current_player_num)
    move = generate_legal_moves(game.state, p.player_num)[0]
    sr, sc = divmod(move.source, 5)
    game.on_grid_select(p, sr, sc)
    game.on_grid_select(p, sr, sc)
    assert p.id not in game.selected_square


def test_win_by_completion_finishes_game():
    game = make_kono(start=True)
    p = game._get_player_by_num(1)
    game.state.board = [None] * 25
    targets = sorted(TARGET_CELLS[1])
    for idx in targets[:6]:
        game.state.board[idx] = Piece(owner_id=p.id, owner_num=1)
    last = targets[6]                       # 24 = (4,4)
    lr, lc = divmod(last, 5)
    src = (lr - 1) * 5 + (lc - 1 if lc > 0 else lc + 1)   # (3,3) = 18
    game.state.board[src] = Piece(owner_id=p.id, owner_num=1)
    game.state.current_player_num = 1
    game.current_player = p
    game.on_grid_select(p, *divmod(src, 5))
    game.on_grid_select(p, lr, lc)
    game.flush_menus()
    assert game.winner_num == 1
    assert game.win_reason == "completed"
    assert game.status == "finished"


def test_stuck_opponent_loses():
    game = make_kono(start=True)
    p1 = game._get_player_by_num(1)
    p2 = game._get_player_by_num(2)
    game.state.board = [None] * 25
    # P2's only piece sits in corner A1. P1 moves C3 -> B2 and blocks its
    # only diagonal. PlayAural rule: a player with no legal move loses.
    _corner_trap(game.state, p2.id, 2, p1.id, 1)
    game.state.board[cell_index(1, 1)] = None
    game.state.board[cell_index(2, 2)] = Piece(owner_id=p1.id, owner_num=1)
    game.state.current_player_num = 1
    game.current_player = p1
    game.on_grid_select(p1, 2, 2)
    game.on_grid_select(p1, 1, 1)
    game.flush_menus()
    assert game.winner_num == 1
    assert game.win_reason == "stuck"
    assert game.status == "finished"
    result = game.build_game_result()
    assert result.custom_data["winner_name"] == p1.name


def test_stuck_announcement_is_third_person_for_others():
    text = Localization.get("en", "ffk-win-stuck-other", player="Alice")
    assert "you" not in text.lower().split()
    assert "Alice" in text
    vi = Localization.get("vi", "ffk-win-stuck-other", player="Alice")
    assert "bạn" not in vi.lower()


def test_completion_result_records_winner():
    game = make_kono(start=True)
    p = game._get_player_by_num(1)
    game.win_reason = "completed"
    game._handle_win(p)
    result = game.build_game_result()
    assert result.custom_data["winner_name"] == p.name
    assert any(p.name in line for line in game.format_end_screen(result, "en"))


def _shuffle(game, player, src, dst):
    game.on_grid_select(player, *divmod(src, 5))
    game.on_grid_select(player, *divmod(dst, 5))
    game.flush_menus()


def test_threefold_repetition_is_a_draw():
    # Neto, World of Abstract Games: a defender can hold a deadlock "and so
    # keep the draw". PlayAural ends it on the third repeat of a position.
    game = make_kono(start=True)
    p1 = game._get_player_by_num(1)
    p2 = game._get_player_by_num(2)
    a1, b2 = cell_index(0, 0), cell_index(1, 1)
    e5, d4 = cell_index(4, 4), cell_index(3, 3)
    game.state.board = [None] * 25
    game.state.board[a1] = Piece(owner_id=p1.id, owner_num=1)
    game.state.board[e5] = Piece(owner_id=p2.id, owner_num=2)
    game.state.current_player_num = 1
    game.current_player = p1
    game.position_counts = {}
    game._record_position()
    for _ in range(2):
        _shuffle(game, p1, a1, b2)
        _shuffle(game, p2, e5, d4)
        _shuffle(game, p1, b2, a1)
        assert game.status == "playing"
        _shuffle(game, p2, d4, e5)
    assert game.status == "finished"
    assert game.win_reason == "repetition"
    assert game.winner_num == 0
    result = game.build_game_result()
    assert result.custom_data["winner_name"] is None
    assert Localization.get("en", "ffk-end-draw-repetition") in game.format_end_screen(
        result, "en"
    )


def test_spectator_has_no_progress_action_or_keybind():
    game = make_kono(start=True)
    game.add_player("Watcher", MockUser("Watcher", uuid="w1"))
    spec = game.players[-1]
    spec.is_spectator = True
    action = game.find_action(game._get_player_by_num(1), "check_progress")
    assert action is not None and action.include_spectators is False
    assert all(k.include_spectators is False for k in game._keybinds["p"])
    # Board review and last move stay open to spectators.
    for action_id in ("check_board", "check_last_move"):
        assert game.find_action(spec, action_id).include_spectators is True


# ----------------------------------------------------------------------------
# Task 5: info actions
# ----------------------------------------------------------------------------


def test_progress_action_counts_home_pieces():
    game = make_kono(start=True)
    p1 = game._get_player_by_num(1)
    user = game.get_user(p1)
    user.clear_messages()
    game._action_check_progress(p1, "check_progress")
    # At game start no P1 pieces sit on opponent target cells -> "0 of 7".
    expected = Localization.get("en", "ffk-progress", home=0, total=7)
    assert expected in user.get_spoken_messages()


def test_last_move_action_reports_none_then_move():
    game = make_kono(start=True)
    p = game._get_player_by_num(game.state.current_player_num)
    user = game.get_user(p)
    user.clear_messages()
    game._action_check_last_move(p, "check_last_move")
    assert Localization.get("en", "ffk-last-move-none") in user.get_spoken_messages()


def test_supports_score_actions_false():
    game = make_kono(start=True)
    assert game.supports_score_actions() is False


# ----------------------------------------------------------------------------
# Regression: moves must be reachable through the action/menu dispatch path
# (the real client sends grid_cell_<r>_<c> action ids, not on_grid_select).
# ----------------------------------------------------------------------------

from ..game_utils.grid_mixin import grid_cell_id  # noqa: E402


def test_turn_menu_exposes_grid_cells_and_select():
    game = make_kono(start=True)
    p = game._get_player_by_num(game.state.current_player_num)
    action_ids = {r.action.id for r in game.get_all_visible_actions(p)}
    assert any(
        a.startswith("grid_cell_") for a in action_ids
    ), "no board cells in turn menu"
    assert game.find_action(p, "grid_select") is not None, "no Enter/select action"


def test_move_through_action_dispatch():
    game = make_kono(start=True)
    p = game._get_player_by_num(game.state.current_player_num)
    move = generate_legal_moves(game.state, p.player_num)[0]
    src_id = grid_cell_id(*divmod(move.source, 5))
    dst_id = grid_cell_id(*divmod(move.destination, 5))
    assert game.find_action(p, src_id) is not None, "source cell action not registered"

    game.execute_action(p, src_id)   # select the piece
    game.flush_menus()
    assert game.selected_square.get(p.id) == move.source

    game.execute_action(p, dst_id)   # move to the destination
    game.flush_menus()
    assert game.state.board[move.destination] is not None
    assert game.state.board[move.source] is None


# ----------------------------------------------------------------------------
# Task 6: bot
# ----------------------------------------------------------------------------


def test_bot_returns_legal_grid_action():
    game = make_kono(start=True)
    p = game._get_player_by_num(game.state.current_player_num)
    from ..games.fivefieldkono.bot import bot_think
    action_id = bot_think(game, p)
    assert action_id is not None and action_id.startswith("grid_cell_")


def test_bot_plays_full_game_to_terminal():
    import random as _r
    _r.seed(1234)
    game = make_kono(start=True)
    from ..games.fivefieldkono.bot import choose_move
    for _ in range(1000):
        if game.status != "playing":
            break
        num = game.state.current_player_num
        p = game._get_player_by_num(num)
        moves = generate_legal_moves(game.state, num)
        assert moves, "stuck should have ended the game"
        mv = choose_move(game.state, num)
        assert mv in moves
        game.on_grid_select(p, *divmod(mv.source, 5))
        game.on_grid_select(p, *divmod(mv.destination, 5))
        game.flush_menus()
    assert game.status == "finished"
