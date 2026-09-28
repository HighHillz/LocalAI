import pytest

from lumen_agent.servers.files import OutsideRoots, resolve_inside


@pytest.fixture
def tree(tmp_path):
    allowed = tmp_path / "allowed"
    secret = tmp_path / "secret"
    (allowed / "sub").mkdir(parents=True)
    secret.mkdir()
    (allowed / "sub" / "note.txt").write_text("hi")
    (secret / "key.txt").write_text("nope")
    return allowed.resolve(), secret.resolve()


def test_inside_paths_resolve(tree):
    allowed, _ = tree
    assert resolve_inside(str(allowed / "sub" / "note.txt"), [allowed]) == allowed / "sub" / "note.txt"
    assert resolve_inside(str(allowed), [allowed]) == allowed


def test_relative_paths_start_in_first_root(tree):
    allowed, _ = tree
    assert resolve_inside("sub/note.txt", [allowed]) == allowed / "sub" / "note.txt"


def test_dotdot_cannot_escape(tree):
    allowed, secret = tree
    with pytest.raises(OutsideRoots):
        resolve_inside(str(allowed / ".." / "secret" / "key.txt"), [allowed])
    with pytest.raises(OutsideRoots):
        resolve_inside("../secret/key.txt", [allowed])


def test_symlink_pointing_outside_is_refused(tree):
    allowed, secret = tree
    (allowed / "link").symlink_to(secret)
    with pytest.raises(OutsideRoots):
        resolve_inside(str(allowed / "link" / "key.txt"), [allowed])


def test_sibling_with_shared_prefix_is_refused(tree, tmp_path):
    allowed, _ = tree
    evil = tmp_path / "allowed-evil"
    evil.mkdir()
    with pytest.raises(OutsideRoots):
        resolve_inside(str(evil), [allowed])


def test_no_roots_refuses_everything(tree):
    allowed, _ = tree
    with pytest.raises(OutsideRoots):
        resolve_inside(str(allowed), [])
    with pytest.raises(OutsideRoots):
        resolve_inside("anything", [])
