"""Invite links, LAN discovery, per-server accounts and private-address rules: no server needed."""

from __future__ import annotations

import json
import socket
import threading
import time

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


# ------------------------------------------------------------------ invite address, recent playdates
def test_lan_address_is_an_ip_this_computer_can_be_reached_on():
    import ipaddress

    from tigerpet.net.host import lan_address
    ip = ipaddress.ip_address(lan_address())
    assert ip.version == 4 and not ip.is_unspecified and not ip.is_multicast


def test_recent_playdates_newest_first_without_duplicates(tmp_path):
    from tigerpet.net.recent import RecentPlaydates
    r = RecentPlaydates(tmp_path)
    assert r.load() == []
    r.remember("Mia's playdate", "192.168.1.20", 8765)
    r.remember("Sam's playdate", "100.101.1.2", 8766)
    r.remember("Mia's playdate", "192.168.1.20", 8765)
    assert [(p["name"], p["host"], p["port"]) for p in RecentPlaydates(tmp_path).load()] == [
        ("Mia's playdate", "192.168.1.20", 8765), ("Sam's playdate", "100.101.1.2", 8766)]
    for i in range(10):
        r.remember(f"P{i}", f"10.0.0.{i + 1}", 8765)
    assert len(r.load()) == 5


@pytest.mark.parametrize("junk", ["not json", "[1, 2]", '{"x": 1}',
                                  '[{"name": "A", "host": "evil host/../", "port": 8765}]',
                                  '[{"name": "A", "host": "10.0.0.1", "port": 99999}]'])
def test_recent_playdates_ignore_a_damaged_file(tmp_path, junk):
    from tigerpet.net.recent import RecentPlaydates
    r = RecentPlaydates(tmp_path)
    r.path.write_text(junk, encoding="utf-8")
    assert r.load() == []
    r.remember("Mia's playdate", "192.168.1.20", 8765)
    assert len(r.load()) == 1


def test_recent_playdates_can_be_forgotten(tmp_path):
    from tigerpet.net.recent import RecentPlaydates
    r = RecentPlaydates(tmp_path)
    r.remember("Mia's playdate", "192.168.1.20", 8765)
    r.clear()
    assert r.load() == [] and not r.path.exists()


@pytest.mark.skipif(not hasattr(socket, "SO_REUSEADDR") or __import__("sys").platform.startswith("win"),
                    reason="TIME_WAIT reuse is a POSIX behaviour")
def test_a_port_that_just_ended_a_playdate_counts_as_free():
    from tigerpet.net.host import _port_free
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    cli = socket.create_connection(("127.0.0.1", port))
    conn, _ = srv.accept()
    conn.close()                 # the server side closes first: its port sits in TIME_WAIT
    cli.close()
    srv.close()
    assert _port_free(port)


class _FlakySocket(socket.socket):
    """A socket whose first receive fails the way Windows reports an oversized or bounced datagram."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._failed = False

    def recvfrom(self, n):
        if not self._failed:
            self._failed = True
            raise ConnectionResetError(10054, "An existing connection was forcibly closed by the remote host")
        return super().recvfrom(n)


def test_responder_keeps_answering_after_a_windows_receive_error(monkeypatch):
    lp = free_udp_port()
    with monkeypatch.context() as m:
        m.setattr(discovery.socket, "socket", _FlakySocket)
        r = discovery.Responder("Mia", 8765, listen_port=lp, bind="127.0.0.1").start()
    try:
        time.sleep(0.1)
        assert discovery.scan(timeout=0.6, port=lp, targets=["127.0.0.1"])
    finally:
        r.stop()


def test_scan_keeps_listening_after_a_windows_receive_error(monkeypatch):
    lp = free_udp_port()
    r = discovery.Responder("Mia", 8765, listen_port=lp, bind="127.0.0.1").start()
    try:
        with monkeypatch.context() as m:
            m.setattr(discovery.socket, "socket", _FlakySocket)
            found = discovery.scan(timeout=0.6, port=lp, targets=["127.0.0.1"])
    finally:
        r.stop()
    assert found == [discovery.Found("Mia", "127.0.0.1", 8765)]


# ---- Tailscale: a friend who is not on your Wi-Fi ----

def test_tailscale_address_is_found_from_the_route_to_tailscale(monkeypatch):
    from tigerpet.net import host
    monkeypatch.setattr(host, "_route_ip", lambda probe: "100.101.102.103")
    monkeypatch.setattr(host, "_cli_ip", lambda: "")
    assert host.tailscale_address() == "100.101.102.103"


def test_a_plain_wifi_address_is_not_taken_for_tailscale(monkeypatch):
    from tigerpet.net import host
    monkeypatch.setattr(host, "_route_ip", lambda probe: "192.168.1.20")
    monkeypatch.setattr(host, "_cli_ip", lambda: "")
    assert host.tailscale_address() == ""


def test_tailscale_address_falls_back_to_the_tailscale_command(monkeypatch):
    from tigerpet.net import host
    monkeypatch.setattr(host, "_route_ip", lambda probe: "")
    monkeypatch.setattr(host, "_cli_ip", lambda: "100.64.0.7")
    assert host.tailscale_address() == "100.64.0.7"


def test_the_tailscale_command_output_is_checked_before_it_is_trusted(monkeypatch):
    from tigerpet.net import host
    monkeypatch.setattr(host, "_route_ip", lambda probe: "")
    monkeypatch.setattr(host, "_cli_ip", lambda: "8.8.8.8")        # not a Tailscale address
    assert host.tailscale_address() == ""
