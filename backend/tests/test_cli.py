import pytest

from app import cli, db


@pytest.mark.parametrize("words", (["status"], ["skip", "3"]))
def test_commands_before_the_first_start_say_so(world, monkeypatch, capsys, words):
    monkeypatch.setattr(db, "connect", lambda: world.conn)
    monkeypatch.setattr("sys.argv", ["cli", *words])
    with pytest.raises(SystemExit):
        cli.main()
    assert "not loaded the invoices yet" in capsys.readouterr().err
