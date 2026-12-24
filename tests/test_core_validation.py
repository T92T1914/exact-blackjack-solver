"""Validate shoe construction before invalid counts enter a solver cache."""

import collections
import enum
import random

import numpy as np
import pytest

from bj import core
from bj.core import CARDS_PER_DECK, RANKS, fresh_shoe, normalize, normalize_shoe, shoe_size


@pytest.mark.parametrize('decks', [0, -1, True, False, 1.5, 2.0, '6', None])
def test_fresh_shoe_rejects_invalid_deck_counts(decks):
    with pytest.raises(ValueError, match='decks must be a positive integer'):
        fresh_shoe(decks)


@pytest.mark.parametrize('decks', [1, 6, 8])
def test_fresh_shoe_preserves_rank_counts(decks):
    shoe = fresh_shoe(decks)
    assert shoe == tuple(count * decks for count in CARDS_PER_DECK)
    assert shoe_size(shoe) == 52 * decks


# A tuple or list of ten plain ints takes a shorter path through normalize_shoe.
# An iterator always takes the general path, so normalize_shoe(iter(x)) is what
# the general path gives for the same counts.

COUNTS = (0, 0, 0, 0, 0, 0, 0, 0, 0, 3)


def _shoes():
    draw = random.Random(20261217)
    yield COUNTS
    yield (0,) * 10
    yield (2 ** 40,) + (0,) * 9
    for decks in range(1, 9):
        yield fresh_shoe(decks)
    for _ in range(200):
        yield tuple(draw.randrange(0, 50) for _ in range(10))


def _forms(counts):
    return (('tuple', tuple(counts)), ('list', list(counts)))


def _outcome(shoe):
    try:
        return ('value', normalize_shoe(shoe))
    except ValueError as error:
        return ('refused', str(error))


class _Rank(enum.IntEnum):
    THREE = 3


class _Refuse(type):
    """Stands in for Integral, so any use of the general path fails the test."""

    def __instancecheck__(cls, instance):
        raise AssertionError('the general path ran')


@pytest.mark.parametrize('counts', list(_shoes()))
def test_plain_int_counts_give_what_the_general_path_gives(counts, monkeypatch):
    expected = normalize_shoe(iter(counts))
    # From here on the general path cannot run, so each answer below comes
    # from the shorter path.
    monkeypatch.setattr(core, 'Integral', _Refuse('Integral', (), {}))
    for form, shoe in _forms(counts):
        found = normalize_shoe(shoe)
        assert found == expected, form
        assert type(found) is tuple, form
        assert all(type(count) is int for count in found), form


OTHER_FORMS = [
    COUNTS[:-1], COUNTS + (0,), (),
    (-1,) + COUNTS[1:], COUNTS[:-1] + (-3,),
    (True,) + COUNTS[1:], (False,) + COUNTS[1:],
    (np.bool_(True),) + COUNTS[1:],
    (0.0,) + COUNTS[1:], (0.5,) + COUNTS[1:], (float('nan'),) + COUNTS[1:],
    ('0',) + COUNTS[1:], (None,) + COUNTS[1:], ([],) + COUNTS[1:],
    (np.int64(3),) + COUNTS[1:], (np.uint8(3),) + COUNTS[1:], (np.int64(-1),) + COUNTS[1:],
    (_Rank.THREE,) + COUNTS[1:],
]


@pytest.mark.parametrize('counts', OTHER_FORMS)
def test_every_other_tuple_or_list_is_refused_or_converted_as_before(counts):
    expected = _outcome(iter(counts))
    for form, shoe in _forms(counts):
        found = _outcome(shoe)
        assert found == expected, form
        if found[0] == 'value':
            assert all(type(count) is int for count in found[1]), form


def test_a_tuple_subclass_comes_back_as_a_plain_tuple():
    Counts = collections.namedtuple('Counts', 'a b c d e f g h i j')
    found = normalize_shoe(Counts(*COUNTS))
    assert found == COUNTS and type(found) is tuple


def test_a_list_is_copied_so_a_later_change_cannot_reach_the_key():
    counts = list(COUNTS)
    found = normalize_shoe(counts)
    counts[-1] = 0
    assert found == COUNTS


def test_a_type_equal_to_int_without_being_int_takes_the_general_path(monkeypatch):
    class Alike(type):
        def __eq__(cls, other):
            return other is int or type.__eq__(cls, other)

        def __hash__(cls):
            return hash(int)

    class Count(metaclass=Alike):
        """Compares like zero, so a path that let it through would return it."""

        def __lt__(self, other):
            return False

        def __gt__(self, other):
            return False

        def __le__(self, other):
            return True

        def __ge__(self, other):
            return True

    assert Count == int  # noqa: E721, the comparison is the point here
    monkeypatch.setattr(core, 'Integral', _Refuse('Integral', (), {}))
    with pytest.raises(AssertionError, match='the general path ran'):
        normalize_shoe((Count(),) + COUNTS[1:])


def test_plain_int_counts_skip_the_abstract_base_class_check(monkeypatch):
    monkeypatch.setattr(core, 'Integral', _Refuse('Integral', (), {}))
    for form, shoe in _forms(fresh_shoe(6)):
        assert normalize_shoe(shoe) == fresh_shoe(6), form
    # The same counts through an iterator take the general path, so the patch is live.
    with pytest.raises(AssertionError, match='the general path ran'):
        normalize_shoe(iter(fresh_shoe(6)))


# A rank whose type is exactly str, or an int once it is turned into text, is
# looked up first in core._PLAIN, which holds every rank. A rank of any other
# type is looked up in core._ALIASES, which lacks 2 to 9, and so is the
# stripped upper case text of whatever the first lookup misses.

class _NoLookup(dict):
    """Stands in for core._ALIASES, so any use of it fails the test."""

    def get(self, *_arguments):
        raise AssertionError('the second table was used')


def test_every_spelling_in_the_new_table_is_found_at_the_first_lookup(monkeypatch):
    spellings = {**core._ALIASES, **{rank: rank for rank in RANKS}}
    # The first lookup misses a padded spelling.
    assert {text: normalize(f' {text} ') for text in spellings} == spellings
    monkeypatch.setattr(core, '_ALIASES', _NoLookup())
    assert {text: normalize(text) for text in spellings} == spellings
    assert [normalize(number) for number in range(1, 11)] == list(RANKS)
    with pytest.raises(AssertionError, match='the second table was used'):
        normalize(' 6 ')


class _Shown(str):
    """Equal to its text and hashed like it, but str() gives something else."""

    def __str__(self):
        return 'shown'


class _Label(str, enum.Enum):
    SIX = '6'


@pytest.mark.parametrize(('rank', 'shown'), [
    ('', "''"), ('0', "'0'"), ('11', "'11'"), ('66', "'66'"), ('six', "'six'"), ('X', "'X'"),
    (0, "'0'"), (11, "'11'"), (-6, "'-6'"), (True, "'True'"), (False, "'False'"),
    (6.0, '6.0'), (None, 'None'), (b'6', "b'6'"), (('6',), "('6',)"),
    (np.int64(11), repr(np.int64(11))), (np.float64(6), repr(np.float64(6))),
    (_Shown('6'), "'6'"), (_Label.SIX, "<_Label.SIX: '6'>"),
])
def test_a_refused_rank_is_named_in_the_message(rank, shown):
    with pytest.raises(ValueError) as refusal:
        normalize(rank)
    assert str(refusal.value) == f'unknown card rank: {shown}'


@pytest.mark.parametrize('rank', [np.int64(6), np.str_('6'), _Rank.THREE, '6\n', '\t6'])
def test_a_rank_of_another_type_or_padded_comes_back_as_a_plain_str(rank):
    found = normalize(rank)
    assert found == str(rank).strip()
    assert type(found) is str


def test_a_str_subclass_equal_to_an_ace_is_found_by_its_text():
    found = normalize(_Shown('A'))
    assert found == 'A' and type(found) is str


def test_a_rank_that_cannot_be_hashed_is_a_type_error():
    with pytest.raises(TypeError, match='list'):
        normalize([])
