import pytest

from podcastificator.config import safe_join


def test_a_plain_name_stays_inside_the_root(tmp_path):
    assert safe_join(tmp_path, "ep", ".yaml") == tmp_path.resolve() / "ep.yaml"


@pytest.mark.parametrize("name", ["..", "../x", "a/../../x", "/etc/passwd", ""])
def test_a_name_leaving_the_root_is_refused(tmp_path, name):
    with pytest.raises(ValueError):
        safe_join(tmp_path, name)


def test_a_symlink_out_of_the_root_is_refused(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    (root / "link").symlink_to(tmp_path)
    with pytest.raises(ValueError):
        safe_join(root, "link/x")
