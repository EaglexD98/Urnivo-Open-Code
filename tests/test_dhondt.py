from fractions import Fraction

import pytest

from src.dhondt import allocate_seats


def test_supervisor_example_and_exact_decimal_quotient():
    result = allocate_seats({'A': 4300, 'B': 2400, 'C': 1000, 'D': 817}, 5)
    assert result.seats == {'A': 3, 'B': 2, 'C': 0, 'D': 0}
    assert result.pending == 0
    assert result.ranking[3].value == Fraction(4300, 3)
    assert sum(item.status == 'Asignado' for item in result.ranking) == 5


def test_zero_votes_do_not_assign_seats():
    result = allocate_seats({'A': 0, 'B': 0}, 5)
    assert result.seats == {'A': 0, 'B': 0}
    assert result.pending == 5 and not result.has_votes
    assert not result.tied_lists


def test_zero_vote_list_never_receives_a_seat():
    result = allocate_seats({'A': 1, 'B': 0}, 5)
    assert result.seats == {'A': 5, 'B': 0}


def test_final_seat_tie_is_not_broken_by_list_order():
    for votes in ({'A': 100, 'B': 100}, {'B': 100, 'A': 100}):
        result = allocate_seats(votes, 3)
        assert result.seats == {'A': 1, 'B': 1}
        assert result.pending == 1 and set(result.tied_lists) == {'A', 'B'}
        assert sum(item.status == 'Empate pendiente' for item in result.ranking) == 2


def test_tie_that_fits_all_remaining_seats_needs_no_tiebreak():
    result = allocate_seats({'A': 100, 'B': 100}, 2)
    assert result.seats == {'A': 1, 'B': 1} and result.pending == 0


def test_display_rounding_cannot_create_an_allocation_tie():
    result = allocate_seats({'A': 1000001, 'B': 1000000}, 1)
    assert result.seats == {'A': 1, 'B': 0} and result.pending == 0


@pytest.mark.parametrize('seats', [0, -1, 101, True, 2.5, None])
def test_invalid_seat_count_is_rejected(seats):
    with pytest.raises(ValueError):
        allocate_seats({'A': 1}, seats)


@pytest.mark.parametrize('votes', [{'A': -1}, {'A': 1.5}, {'A': True}, {'': 1}])
def test_invalid_vote_input_is_rejected(votes):
    with pytest.raises(ValueError):
        allocate_seats(votes, 5)


def test_allocation_matches_independent_iterative_reference():
    import random
    rng = random.Random(20261112)
    checked = 0
    for _ in range(200):
        votes = {f'L{index}': rng.randint(0, 10000) for index in range(rng.randint(2, 12))}
        seats = rng.randint(1, 25)
        actual = allocate_seats(votes, seats)
        if actual.pending or not actual.has_votes:
            continue
        reference = dict.fromkeys(votes, 0)
        for _ in range(seats):
            winner = max(votes, key=lambda key: Fraction(votes[key], reference[key] + 1))
            reference[winner] += 1
        assert actual.seats == reference
        assert sum(actual.seats.values()) == seats
        checked += 1
    assert checked >= 190
