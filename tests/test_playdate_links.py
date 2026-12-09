"""Invite links, LAN discovery, per-server accounts and private-address rules: no server needed."""

from __future__ import annotations

import json
import socket
import threading

import pytest

from tigerpet.net import discovery
from tigerpet.net.account import Account, AccountStore
from tigerpet.net.invite import InviteError, make_link, parse_code, parse_link
from tigerpet.net.urls import normalise


# ------------------------------------------------------------------ invite links
def test_invite_link_round_trip():
    link = make_link("192.168.1.20", 8765, "ABCDEF")
    assert link == "tigerpet://192.168.1.20:8765/ABCDEF"
    assert parse_link(link) == ("192.168.1.20", 8765, "ABCDEF")


def test_invite_link_forgives_spaces_case_and_a_trailing_slash():
    assert parse_link("  TigerPet://mia-laptop.local:8766/abcdef/ \n") == ("mia-laptop.local", 8766, "ABCDEF")


def test_invite_link_with_ipv6_host():
    link = make_link("fd00::5", 8765, "ABCDEF")
    assert link == "tigerpet://[fd00::5]:8765/ABCDEF"
    assert parse_link(link) == ("fd00::5", 8765, "ABCDEF")


@pytest.mark.parametrize("bad", ["", "hello", "http://1.2.3.4:8765/ABCDEF", "tigerpet://1.2.3.4/ABCDEF",
                                 "tigerpet://1.2.3.4:99999/ABCDEF", "tigerpet://1.2.3.4:8765/ABC",
                                 "tigerpet://1.2.3.4:8765/ABCDE1", "tigerpet://bad host:8765/ABCDEF",
                                 "tigerpet://1.2.3.4:8765/ABCDEF?x=1", "tigerpet://:8765/ABCDEF",
                                 "tigerpet://" + "a" * 300 + ":8765/ABCDEF"])
def test_garbage_links_are_refused(bad):
    with pytest.raises(InviteError):
        parse_link(bad)


def test_bare_codes():
    assert parse_code(" abc def ") == "ABCDEF"
    assert parse_code("ab-cd-ef") == "ABCDEF"
    with pytest.raises(InviteError):
        parse_code("ABCDE")
    with pytest.raises(InviteError):
        parse_code("ABCDE0")                       # 0 is not in the code alphabet (looks like O)


# ------------------------------------------------------------------ private addresses
@pytest.mark.parametrize("host", ["100.64.0.1", "100.101.102.103", "mia-laptop", "mia.local", "192.168.0.4",
                                  "10.1.2.3", "localhost", "[fd00::5]"])
def test_home_networks_and_tailscale_count_as_private(host):
    base, ws, secure = normalise(f"http://{host}:8765")
    assert not secure and ws.startswith("ws://")


@pytest.mark.parametrize("host", ["8.8.8.8", "example.com", "100.128.0.1"])
def test_internet_hosts_still_need_https(host):
    with pytest.raises(ValueError):
        normalise(f"http://{host}:8765")


# ------------------------------------------------------------------ discovery
def free_udp_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def test_discovery_round_trip_on_loopback():
    lp = free_udp_port()
    r = discovery.Responder("Mia's playdate", 8766, listen_port=lp, bind="127.0.0.1").start()
    try:
        found = discovery.scan(timeout=0.6, port=lp, targets=["127.0.0.1"])
    finally:
        r.stop()
    assert found == [discovery.Found("Mia's playdate", "127.0.0.1", 8766)]


def test_the_answer_is_small_and_says_nothing_about_who_is_there():
    answer = discovery.answer("M" * 500, 8765)
    assert len(answer) <= 256
    data = json.loads(answer)
    assert set(data) == {"tp", "name", "port"} and len(data["name"]) <= 32


def test_responder_ignores_junk_and_keeps_answering():
    lp = free_udp_port()
    r = discovery.Responder("Mia", 8765, listen_port=lp, bind="127.0.0.1").start()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.3)
        for junk in (b"", b"hello", b"TIGERPET?2", b"\xff" * 2000, b"TIGERPET?1extra"):
            s.sendto(junk, ("127.0.0.1", lp))
        with pytest.raises(socket.timeout):
            s.recvfrom(512)                               # nothing answers junk
        s.close()
        assert discovery.scan(timeout=0.5, port=lp, targets=["127.0.0.1"])
    finally:
        r.stop()


def test_scan_ignores_bad_answers():
    lp = free_udp_port()
    srv = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    srv.bind(("127.0.0.1", lp))
    replies = [b"not json", b'{"tp": 1, "name": "old", "port": 8765}', b'{"tp": 2, "name": 5, "port": 8765}',
               b'{"tp": 2, "name": "x", "port": 70000}', b"[1, 2]", b'{"tp": 2, "name": "Ok", "port": 8770}']

    def fake():
        srv.settimeout(2)
        try:
            _, addr = srv.recvfrom(64)
            for r in replies:
                srv.sendto(r, addr)
        except OSError:
            pass
    t = threading.Thread(target=fake, daemon=True)
    t.start()
    found = discovery.scan(timeout=0.6, port=lp, targets=["127.0.0.1"])
    srv.close()
    assert found == [discovery.Found("Ok", "127.0.0.1", 8770)]


# ------------------------------------------------------------------ accounts per server
def test_accounts_are_kept_per_server(tmp_path):
    store = AccountStore(tmp_path)
    a = Account("http://192.168.1.20:8765", "a" * 32, "s1", name="Ben")
    b = Account("http://192.168.1.30:8765", "b" * 32, "s2", name="Ben")
    store.save(a)
    store.save(b)
    assert store.load("http://192.168.1.20:8765") == a
    assert store.load("http://192.168.1.30:8765") == b
    assert store.load() == b                                       # the last one used
    assert store.load("http://10.0.0.1:8765") is None
    store.delete("http://192.168.1.30:8765")
    assert store.load("http://192.168.1.30:8765") is None and store.load("http://192.168.1.20:8765") == a


def test_an_old_single_account_file_still_loads(tmp_path):
    (tmp_path / "multiplayer_account.json").write_text(json.dumps(
        {"server": "https://pets.example", "user": "u" * 32, "secret": "k", "friend_code": "F", "name": "Ben"}))
    store = AccountStore(tmp_path)
    assert store.load("https://pets.example").user == "u" * 32
    assert store.load().server == "https://pets.example"
