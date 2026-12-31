"""Tests for the shared data models.

Everything here uses hand-built records, so no Git is needed.
"""

import dataclasses
from datetime import datetime, timedelta, timezone

import pytest

from src import analyzer, exporter, git_parser, models
from src.models import Commit, Person, Ref

AUTHOR = Person("Ada", "ada@example.com")
COMMITTER = Person("Bob", "bob@example.com")


def make_commit(**fields):
    values = dict(
        hash="a" * 40, parents=(), author=AUTHOR,
        authored_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
        committer=COMMITTER,
        committed_at=datetime(2024, 1, 2, tzinfo=timezone(timedelta(hours=-8))),
        subject="subject", body="",
    )
    return Commit(**(values | fields))


# --- Compatibility ------------------------------------------------------


@pytest.mark.parametrize("name", ["Commit", "Person"])
def test_earlier_import_paths_give_the_same_classes(name):
    assert getattr(git_parser, name) is getattr(models, name)
    assert getattr(analyzer, name) is getattr(models, name)


def test_exporter_uses_the_shared_models():
    assert exporter.Commit is models.Commit


def test_models_are_immutable():
    with pytest.raises(dataclasses.FrozenInstanceError):
        make_commit().subject = "changed"
    with pytest.raises(dataclasses.FrozenInstanceError):
        Ref("refs/heads/main", "a" * 40, "a" * 40).is_head = True


# --- Commit -------------------------------------------------------------


@pytest.mark.parametrize(
    "parents, is_root, is_merge",
    [
        ((), True, False),
        (("b" * 40,), False, False),
        (("b" * 40, "c" * 40), False, True),
        (("b" * 40, "c" * 40, "d" * 40), False, True),  # An octopus merge.
    ],
)
def test_commit_shape_follows_its_parents(parents, is_root, is_merge):
    commit = make_commit(parents=parents)
    assert (commit.is_root, commit.is_merge) == (is_root, is_merge)


def test_author_and_committer_are_kept_apart():
    commit = make_commit()
    assert commit.author != commit.committer
    assert commit.authored_at != commit.committed_at
    assert commit.committed_at.utcoffset() == timedelta(hours=-8)


def test_short_hash_and_message():
    assert make_commit().short_hash == "aaaaaaa"
    assert make_commit().message == "subject"
    assert make_commit(body="line 1\n\nline 2").message == "subject\n\nline 1\n\nline 2"


# --- Ref ----------------------------------------------------------------


@pytest.mark.parametrize(
    "name, kind, short_name",
    [
        ("refs/heads/main", "branch", "main"),
        ("refs/heads/feature/login", "branch", "feature/login"),
        ("refs/remotes/origin/main", "remote", "origin/main"),
        ("refs/tags/v1.0", "tag", "v1.0"),
        ("refs/stash", "other", "stash"),
        ("refs/notes/commits", "other", "notes/commits"),
        # A branch whose own name starts with "refs/tags/" is still a branch.
        ("refs/heads/refs/tags/x", "branch", "refs/tags/x"),
    ],
)
def test_ref_kind_and_short_name(name, kind, short_name):
    ref = Ref(name, "a" * 40, "a" * 40)
    assert (ref.kind, ref.short_name) == (kind, short_name)


def test_symbolic_ref():
    alias = Ref(
        "refs/remotes/origin/HEAD", "a" * 40, "a" * 40,
        symbolic_target="refs/remotes/origin/main",
    )
    assert alias.is_symbolic
    assert not Ref("refs/heads/main", "a" * 40, "a" * 40).is_symbolic
