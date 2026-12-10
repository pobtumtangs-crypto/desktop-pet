"""The Online window: two big buttons, a playdate panel, and a small Settings dialog.

Real apps, a real in-app server, real sockets and windows. Run with ``tools/run_gui_tests.sh``.
"""

from __future__ import annotations

import os
import shutil
import sys

import pytest

pytestmark = pytest.mark.skipif(
    not os.environ.get("DISPLAY") or not shutil.which("xdotool") or not sys.platform.startswith("linux"),
    reason="needs an X11 display and xdotool (run tools/run_gui_tests.sh)")

from test_gui_playdate import make_app, playdate, uid  # noqa: E402,F401
from test_gui_smoke import pump, qapp, wait_for  # noqa: E402,F401


def window(app):
    app.open_online()
    win = app.mp.window
    pump(50)
    return win


@pytest.fixture
def yes(monkeypatch):
    """Answer every confirmation with Yes and record the information boxes shown."""
    from PySide6.QtWidgets import QMessageBox
    shown = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: shown.append(a[2] if len(a) > 2 else k))
    return shown


def start_from_window(app):
    win = window(app)
    win.start_btn.click()
    assert wait_for(lambda: win.page() == "playdate" and app.mp.playdate.get("code"), 15000), \
        (app.mp.status, app.mp.detail)
    pump(50)
    return win


# ----------------------------------------------------------------------------- welcome
def test_welcome_is_two_big_buttons_and_no_server_box(make_app):
    from PySide6.QtWidgets import QLineEdit, QTabWidget
    app = make_app("Solo")
    win = window(app)
    assert win.isVisible() and win.page() == "welcome"
    assert win.start_btn.text() == "Start a playdate" and win.start_btn.isEnabled()
    assert win.join_btn.text() == "Join a playdate"
    assert "Solo" in win.name_label.text()
    assert "same Wi-Fi" in win.hint.text() and "ever shared" in win.hint.text()
    assert not win.findChildren(QTabWidget)
    assert not [e for e in win.findChildren(QLineEdit) if e.isVisible()]
    assert app.mp.status == "off" and app.mp.client is None and app.mp.hosting is None
    assert "Settings" in win.settings_btn.text()


def test_start_is_disabled_with_the_reason_when_hosting_is_not_possible(make_app, monkeypatch):
    import tigerpet.net.host as host
    monkeypatch.setattr(host, "available", lambda: (False, "hosting needs Python 3.11 or newer"))
    win = window(make_app("Solo"))
    win.refresh()
    assert not win.start_btn.isEnabled()
    assert "Python 3.11" in win.start_reason.text() and win.start_reason.isVisible()
    assert win.join_btn.isEnabled()


def test_status_in_plain_words():
    from types import SimpleNamespace as NS

    from tigerpet.ui.mp_window import status_words
    assert status_words(NS(status="online", detail="", playdate={"role": "host"})) == "Connected"
    assert status_words(NS(status="reconnecting", detail="timeout", playdate={})) == "Lost connection – trying again…"
    assert status_words(NS(status="connecting", detail="", playdate={"role": "guest"})) == "Joining…"
    assert status_words(NS(status="connecting", detail="", playdate={"role": "host"})) == "Starting…"
    assert status_words(NS(status="off", detail="Mia ended the playdate", playdate={})) == "Mia ended the playdate"
    assert "http" not in status_words(NS(status="error", detail="could not reach http://1.2.3.4:8765", playdate={}))


# ----------------------------------------------------------------------------- hosting
def test_starting_shows_the_code_and_a_copyable_invite_link(make_app, yes):
    from PySide6.QtWidgets import QApplication

    from tigerpet.net.host import lan_address
    from tigerpet.net.invite import parse_link
    mia = make_app("Mia", skin="bunny")
    win = start_from_window(mia)
    code, port = mia.mp.playdate["code"], mia.mp.playdate["port"]
    assert code in win.code_label.text()
    assert win.status.text() == "Connected" and "Mia's playdate" in win.title.text()
    assert win.here_names() == ["Mia (you)"]
    assert win.leave_btn.text() == "End playdate"
    assert not (win.chat.expanded or win.together.expanded or win.friends.expanded)
    win.copy_link.click()
    assert parse_link(QApplication.clipboard().text()) == (lan_address(), port, code)
    assert yes == []                                  # Linux: no firewall heads-up


def test_first_hosting_on_windows_or_mac_warns_about_the_firewall_once(make_app, yes):
    mia = make_app("Mia")
    win = window(mia)
    win.platform = "win32"
    win.start_btn.click()
    assert wait_for(lambda: mia.mp.playdate.get("code"), 15000)
    assert len(yes) == 1 and "Allow" in yes[0] and mia.settings.mp_firewall_noted
    win.leave_btn.click()
    assert wait_for(lambda: win.page() == "welcome" and mia.mp.hosting is None, 8000)
    win.start_btn.click()
    assert wait_for(lambda: mia.mp.playdate.get("code"), 15000)
    assert len(yes) == 1


# ----------------------------------------------------------------------------- joining
def test_join_by_picking_the_playdate_found_on_the_wifi(make_app, yes):
    mia = make_app("Mia", skin="bunny")
    start_from_window(mia)
    ben = make_app("Ben", skin="red_fox", x=1200.0)
    win = window(ben)
    win.join_btn.click()
    assert win.page() == "join" and win.code_edit.isVisible() and win.link_edit.isVisible()
    assert wait_for(lambda: any("Mia's playdate" in win.found.item(i).text() for i in range(win.found.count())), 8000)
    row = next(i for i in range(win.found.count()) if "Mia's playdate" in win.found.item(i).text())
    win.found.setCurrentRow(row)
    win.code_edit.setText(mia.mp.playdate["code"].lower())
    win.join_go.click()
    assert wait_for(lambda: ben.mp.state.in_room and win.page() == "playdate", 15000), (ben.mp.status, ben.mp.detail)
    assert wait_for(lambda: sorted(win.here_names()) == ["Ben (you)", "Mia"], 4000), win.here_names()
    assert win.leave_btn.text() == "Leave" and win.status.text() == "Connected"
    # next time, the playdate is remembered and listed first
    win.leave_btn.click()
    assert wait_for(lambda: win.page() == "welcome" and ben.mp.status == "off", 6000)
    win.join_btn.click()
    assert "Mia's playdate" in win.found.item(0).text()


def test_join_by_pasting_the_invite_link(make_app, yes):
    from tigerpet.net.invite import make_link
    mia = make_app("Mia")
    start_from_window(mia)
    ben = make_app("Ben", x=1200.0)
    win = window(ben)
    win.join_btn.click()
    win.link_edit.setText("  " + make_link("127.0.0.1", mia.mp.playdate["port"], mia.mp.playdate["code"]) + " ")
    win.join_go.click()
    assert wait_for(lambda: ben.mp.state.in_room and win.page() == "playdate", 15000)


def test_a_wrong_code_explains_itself_on_the_join_screen(make_app, yes):
    mia = make_app("Mia")
    start_from_window(mia)
    ben = make_app("Ben", x=1200.0)
    win = window(ben)
    win.join_btn.click()
    win.code_edit.setText("hi")
    win.found.setCurrentRow(-1)
    win.join_go.click()
    assert "6 letters" in win.join_error.text() and win.page() == "join"
    win.link_edit.setText(f"tigerpet://127.0.0.1:{mia.mp.playdate['port']}/ZZZZZZ")
    win.join_go.click()
    assert wait_for(lambda: win.page() == "join" and win.join_error.text(), 10000)
    assert "code" in win.join_error.text().lower() and not ben.mp.state.in_room


def test_ending_asks_first_and_the_guest_sees_it_in_words(make_app, yes):
    mia, ben = playdate(make_app)
    mwin, bwin = window(mia), window(ben)
    assert bwin.page() == "playdate"
    mwin.leave_btn.click()
    assert wait_for(lambda: bwin.page() == "welcome" and "Mia ended the playdate" in bwin.notice.text(), 8000)
    assert mwin.page() == "welcome" and mia.mp.hosting is None


# ----------------------------------------------------------------------------- inside a playdate
def test_chat_together_and_friends_fold_open(make_app, yes):
    mia, ben = playdate(make_app)
    bwin, mwin = window(ben), window(mia)
    bwin.chat.button.click()
    assert bwin.chat.expanded and bwin.chat_edit.isVisible()
    bwin.chat_edit.setText("hi Mia!")
    bwin.chat_send.click()
    assert wait_for(lambda: any(m["text"] == "hi Mia!" for m in mia.mp.state.chat), 4000)
    assert wait_for(lambda: "hi Mia!" in mwin.chat_log.toPlainText(), 2000)
    # shared activities belong to the host; the guest sees why the buttons are off
    bwin.together.button.click()
    assert not bwin.activity_buttons["group_dance"].isEnabled() and "Mia" in bwin.together_note.text()
    mwin.together.button.click()
    mwin.activity_buttons["group_dance"].click()
    assert wait_for(lambda: ben.pet.animator.name == "dance", 6000)
    mwin.stop_btn.click()
    # be friends with one click, no codes
    bwin.friends.button.click()
    assert bwin.people_here.count() == 1
    bwin.people_here.setCurrentRow(0)
    bwin.befriend_btn.click()
    assert wait_for(lambda: any(r["id"] == uid(ben) for r in mia.mp.state.incoming), 4000)
    assert wait_for(lambda: "(1)" in mwin.friends.button.text(), 2000)


# ----------------------------------------------------------------------------- settings
def test_settings_keep_the_server_address_under_advanced(make_app, yes):
    app = make_app("Solo")
    win = window(app)
    win.settings_btn.click()
    dlg = win.settings_dialog
    assert wait_for(lambda: dlg.isVisible(), 2000)
    assert dlg.social.isChecked() and dlg.invites_policy.count() == 2 and dlg.visits_policy.count() == 2
    assert dlg.delete_btn.isVisible()
    assert not dlg.advanced.expanded and not dlg.server_edit.isVisible()
    dlg.advanced.button.click()
    assert dlg.server_edit.isVisible() and dlg.key_edit.isVisible()
    dlg.social.setChecked(False)
    assert app.settings.mp_social is False
    dlg.close()


def test_delete_my_online_data_forgets_accounts_and_playdates(make_app, yes):
    mia, ben = playdate(make_app)
    assert ben.mp.store.path.exists() and ben.mp.recent.load()
    win = window(ben)
    win.settings_btn.click()
    win.settings_dialog.delete_btn.click()
    assert wait_for(lambda: ben.mp.status == "off", 4000)
    assert not ben.mp.store.path.exists() and ben.mp.recent.load() == []
    assert win.page() == "welcome"


def test_other_peoples_names_and_messages_are_shown_as_plain_text(make_app, yes):
    """A name or message like <h1>…</h1> must show as typed, never as formatting."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QLabel
    mia = make_app("Mia", skin="bunny")
    start_from_window(mia)
    ben = make_app("<h1>Ben</h1>", x=1200.0)
    guest = ben.ensure_mp()
    assert guest.join_playdate("127.0.0.1", mia.mp.playdate["port"], mia.mp.playdate["code"]) is None
    assert wait_for(lambda: len(mia.mp.state.room["members"]) == 2, 15000)
    guest.send({"t": "say", "to": uid(mia), "text": "<font size=40>hi</font>"})
    mwin, bwin = window(mia), window(ben)
    assert wait_for(lambda: "<font" in mwin.toast_line.text(), 4000)
    pump(100)
    for win in (mwin, bwin):
        rich = [w.text() for w in win.findChildren(QLabel)
                if "<" in w.text() and ("Ben</h1>" in w.text() or "<font" in w.text() or "Mia" in w.text())
                and w.textFormat() != Qt.TextFormat.PlainText]
        assert rich == [], rich


# ----------------------------------------------------------------------------- friends far away (Tailscale)
def test_with_tailscale_running_one_click_copies_a_link_for_a_friend_far_away(make_app, yes, monkeypatch):
    from PySide6.QtWidgets import QApplication

    import tigerpet.net.host as host
    from tigerpet.net.invite import parse_link
    monkeypatch.setattr(host, "tailscale_address", lambda: "100.101.102.103")
    mia = make_app("Mia", skin="bunny")
    win = start_from_window(mia)
    assert wait_for(lambda: win.far_btn.text() == "Copy link for a friend far away", 5000), win.far_btn.text()
    win.far_btn.click()
    assert parse_link(QApplication.clipboard().text()) == (
        "100.101.102.103", mia.mp.playdate["port"], mia.mp.playdate["code"])


def test_without_tailscale_the_far_button_walks_you_through_it_and_notices_when_it_is_running(
        make_app, yes, monkeypatch):
    import tigerpet.net.host as host
    state = {"ip": ""}
    monkeypatch.setattr(host, "tailscale_address", lambda: state["ip"])
    mia = make_app("Mia", skin="bunny")
    win = start_from_window(mia)
    assert wait_for(lambda: win.far_btn.text() == "Friend far away? Set it up", 5000), win.far_btn.text()
    win.far_btn.click()
    assert win.far_dialog.isVisible()
    text = win.far_dialog.text()
    assert "tailscale.com/download" in text and "both" in text.lower()
    state["ip"] = "100.64.9.9"
    win.far_dialog.check_btn.click()
    assert wait_for(lambda: win.far_btn.text() == "Copy link for a friend far away", 5000)
    assert not win.far_dialog.isVisible() or "ready" in win.far_dialog.status.text().lower()


def test_the_join_screen_tells_a_far_away_guest_what_to_do(make_app, yes):
    win = window(make_app("Solo"))
    win.join_btn.click()
    pump(50)
    assert "Tailscale" in win.far_hint.text() and win.far_hint.isVisible()
    win.far_help_btn.click()
    assert win.far_dialog.isVisible()
