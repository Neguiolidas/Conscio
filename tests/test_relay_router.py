# tests/test_relay_router.py
"""Relay router (agent + chat) — lib side.

Routing fields live at the TOP of the envelope {from, to, type, payload},
never in _meta (display-only). The runtime stamps them on send; the
receiver validates them against live state after auth and only then
routes on them. Without them the message keeps the current behaviour
(routed by `to` alone).
"""
import json

import pytest

from conscio.engine import ConsciousnessEngine
from conscio.liaison import directory, halls, mailbox, relay_net
from conscio.mcp.seen import SeenStore
from conscio.mcp.server import Bindings


def _publish(*ids):
    for cid in ids:
        directory.publish({"instance_id": cid,
                           "spool": str(directory.spool_dir(cid)), "url": ""})


def _bind(tmp_path, *, instance_id, relay=True, can_create_halls=False):
    eng = ConsciousnessEngine("glm-5.1", storage_path=tmp_path)
    seen = SeenStore(tmp_path / "mcp_seen.db")
    b = Bindings(eng, seen, adapter_name=None, workspace_id="ws",
                 self_instance_id=instance_id,
                 liaison_db=tmp_path / "liaison.db",
                 relay=relay, can_create_halls=can_create_halls)
    return b, eng, seen


def _spool_envelopes(peer):
    d = directory.spool_dir(peer)
    return [json.loads(p.read_text(encoding="utf-8"))
            for p in sorted(d.glob("*.json"))]


def _base_msg():
    return {"from": "a", "to": "b", "type": "chat",
            "payload": {"text": "oi", "_meta": {"from": {"id": "a"}}}}


# ── mailbox.stamp_routing ──────────────────────────────────────────────

class TestStampRouting:
    def test_both_fields_stamped_on_top(self):
        out = mailbox.stamp_routing(_base_msg(), agent="agent:testador",
                                    chat="uuid-1")
        assert out["agent"] == "agent:testador"
        assert out["chat"] == "uuid-1"
        assert out["from"] == "a" and out["to"] == "b"
        assert out["type"] == "chat"

    def test_returns_a_copy_leaves_input_untouched(self):
        msg = _base_msg()
        out = mailbox.stamp_routing(msg, agent="agent:x", chat="c")
        assert out is not msg
        assert "agent" not in msg and "chat" not in msg
        assert out["agent"] == "agent:x" and out["chat"] == "c"

    def test_meta_and_payload_never_touched(self):
        msg = _base_msg()
        out = mailbox.stamp_routing(msg, agent="agent:x", chat="c")
        assert out["payload"] is msg["payload"]       # same object, not a copy
        assert "_meta" not in out                     # no top-level _meta added
        assert out["payload"]["_meta"] == {"from": {"id": "a"}}
        assert "agent" not in out["payload"]
        assert "chat" not in out["payload"]

    def test_only_agent(self):
        out = mailbox.stamp_routing(_base_msg(), agent="agent:x")
        assert out["agent"] == "agent:x"
        assert "chat" not in out

    def test_only_chat(self):
        out = mailbox.stamp_routing(_base_msg(), chat="uuid-9")
        assert out["chat"] == "uuid-9"
        assert "agent" not in out

    def test_neither_omits_both(self):
        out = mailbox.stamp_routing(_base_msg())
        assert "agent" not in out and "chat" not in out
        assert out == _base_msg()

    @pytest.mark.parametrize("bad", ["", 123, 1.5, ["x"], {"id": "x"}, True])
    def test_bad_agent_raises(self, bad):
        with pytest.raises(ValueError):
            mailbox.stamp_routing(_base_msg(), agent=bad)

    @pytest.mark.parametrize("bad", ["", 123, 1.5, ["x"], {"id": "x"}, True])
    def test_bad_chat_raises(self, bad):
        with pytest.raises(ValueError):
            mailbox.stamp_routing(_base_msg(), chat=bad)

    def test_none_is_omission_not_error(self):
        out = mailbox.stamp_routing(_base_msg(), agent=None, chat=None)
        assert "agent" not in out and "chat" not in out


# ── relay_net.validate_msg ─────────────────────────────────────────────

class TestValidateMsgRouting:
    def test_valid_routing_fields_accepted(self):
        relay_net.validate_msg({
            "from": "a", "to": "b", "type": "chat", "payload": {},
            "agent": "agent:testador", "chat": "uuid-1"})

    def test_absent_routing_fields_accepted(self):
        relay_net.validate_msg({
            "from": "a", "to": "b", "type": "chat", "payload": {}})

    @pytest.mark.parametrize("bad", ["", 123, ["x"], {"id": "x"}])
    def test_bad_agent_rejected(self, bad):
        with pytest.raises(ValueError):
            relay_net.validate_msg({
                "from": "a", "to": "b", "type": "chat", "payload": {},
                "agent": bad})

    @pytest.mark.parametrize("bad", ["", 123, ["x"], {"id": "x"}])
    def test_bad_chat_rejected(self, bad):
        with pytest.raises(ValueError):
            relay_net.validate_msg({
                "from": "a", "to": "b", "type": "chat", "payload": {},
                "chat": bad})


# ── halls.is_member ────────────────────────────────────────────────────

class TestIsMember:
    def _fixture_hall(self):
        """owner--team: A declared, B imported, C joined-then-left, D
        stranger with a card, E imported without a card."""
        _publish("OWNER", "A", "B", "C", "D")
        doc = halls.create_hall(owner="OWNER", name="team")
        hall_id = doc["hall_id"]
        assert halls.join(instance_id="A", hall_id=hall_id) is True
        assert halls.join(instance_id="C", hall_id=hall_id) is True
        assert halls.leave(instance_id="C", hall_id=hall_id) is True
        assert halls.import_members(hall_id=hall_id, owner="OWNER",
                                   instance_ids=["B", "E"]) == 2
        return hall_id

    def test_agrees_with_members_of(self):
        hall_id = self._fixture_hall()
        listed = {m["instance_id"] for m in halls.members_of(hall_id)}
        for cid, expected in (("OWNER", True), ("A", True), ("B", True),
                              ("C", False), ("D", False), ("E", False),
                              ("NOBODY", False)):
            assert halls.is_member(hall_id, cid) is expected, cid
            assert (cid in listed) is expected, cid

    def test_invalid_ids_are_not_members(self):
        assert halls.is_member("", "A") is False
        assert halls.is_member("no-such-hall", "") is False
        assert halls.is_member("../evil", "A") is False


# ── server._deliver_to_peer / _send_to_peer threading ──────────────────

class TestDeliverThreading:
    def test_deliver_stamps_explicit_routing(self, tmp_path):
        b, eng, seen = _bind(tmp_path, instance_id="SENDER")
        _publish("MEMBER")
        try:
            ok, reason = b._deliver_to_peer("MEMBER", "chat", {"text": "oi"},
                                            None, agent="agent:testador",
                                            chat="uuid-1")
            assert ok is True, reason
            envs = _spool_envelopes("MEMBER")
            assert len(envs) == 1
            env = envs[0]
            assert env["agent"] == "agent:testador"
            assert env["chat"] == "uuid-1"
            assert env["payload"] == {"text": "oi"}   # nothing leaked in
            assert "_meta" not in env["payload"]
        finally:
            seen.close()
            eng.close()

    def test_deliver_without_routing_omits_both(self, tmp_path):
        b, eng, seen = _bind(tmp_path, instance_id="SENDER")
        _publish("MEMBER")
        try:
            ok, _ = b._deliver_to_peer("MEMBER", "chat", {"text": "oi"}, None)
            assert ok is True
            env = _spool_envelopes("MEMBER")[0]
            assert "agent" not in env and "chat" not in env
        finally:
            seen.close()
            eng.close()

    def test_send_to_peer_hall_member_stamps_both(self, tmp_path):
        b, eng, seen = _bind(tmp_path, instance_id="SENDER",
                             can_create_halls=True)
        _publish("SENDER", "MEMBER")
        try:
            hall_id = b._hall_create({"name": "team"})["hall"]["hall_id"]
            assert halls.join(instance_id="MEMBER", hall_id=hall_id) is True
            b._send_to_peer(from_instance="SENDER", to_instance="MEMBER",
                            type="chat", payload={"text": "oi"},
                            hall={"id": hall_id, "function": "executor"})
            env = _spool_envelopes("MEMBER")[0]
            assert env["chat"] == hall_id
            assert env["agent"] == "SENDER"
        finally:
            seen.close()
            eng.close()

    def test_send_to_peer_hall_nonmember_stamps_chat_only(self, tmp_path):
        b, eng, seen = _bind(tmp_path, instance_id="SENDER",
                             can_create_halls=True)
        _publish("SENDER", "MEMBER")
        try:
            hall_id = b._hall_create({"name": "team"})["hall"]["hall_id"]
            assert halls.join(instance_id="MEMBER", hall_id=hall_id) is True
            # SENDER created the hall (auto-member) then left it: declined.
            assert b._hall_leave({"hall_id": hall_id})["ok"] is True
            assert halls.is_member(hall_id, "SENDER") is False
            b._send_to_peer(from_instance="SENDER", to_instance="MEMBER",
                            type="chat", payload={"text": "oi"},
                            hall={"id": hall_id, "function": "executor"})
            env = _spool_envelopes("MEMBER")[0]
            assert env["chat"] == hall_id
            assert "agent" not in env
        finally:
            seen.close()
            eng.close()

    def test_send_to_peer_imported_sender_stamps_agent(self, tmp_path):
        """Membership by import (never joined) still counts: halls.py knows
        the sender as a member through the owner's doc."""
        b, eng, seen = _bind(tmp_path, instance_id="SENDER")
        _publish("OWNER", "SENDER", "MEMBER")
        try:
            doc = halls.create_hall(owner="OWNER", name="team")
            hall_id = doc["hall_id"]
            assert halls.import_members(hall_id=hall_id, owner="OWNER",
                                       instance_ids=["SENDER"]) == 1
            assert halls.is_member(hall_id, "SENDER") is True
            b._send_to_peer(from_instance="SENDER", to_instance="MEMBER",
                            type="chat", payload={"text": "oi"},
                            hall={"id": hall_id, "function": "executor"})
            env = _spool_envelopes("MEMBER")[0]
            assert env["chat"] == hall_id
            assert env["agent"] == "SENDER"
        finally:
            seen.close()
            eng.close()

    def test_send_to_peer_without_hall_omits_both(self, tmp_path):
        b, eng, seen = _bind(tmp_path, instance_id="SENDER")
        _publish("MEMBER")
        try:
            b._send_to_peer(from_instance="SENDER", to_instance="MEMBER",
                            type="chat", payload={"text": "oi"})
            env = _spool_envelopes("MEMBER")[0]
            assert "agent" not in env and "chat" not in env
        finally:
            seen.close()
            eng.close()

    def test_hall_send_end_to_end(self, tmp_path):
        b, eng, seen = _bind(tmp_path, instance_id="SENDER",
                             can_create_halls=True)
        _publish("SENDER", "MEMBER")
        try:
            hall_id = b._hall_create({"name": "team"})["hall"]["hall_id"]
            assert halls.join(instance_id="MEMBER", hall_id=hall_id) is True
            res = b._hall_send({"hall_id": hall_id, "type": "chat",
                                "payload": {"text": "oi"}})
            assert res["ok"] is True and res["delivered"] == 1
            env = _spool_envelopes("MEMBER")[0]
            assert env["chat"] == hall_id
            assert env["agent"] == "SENDER"
            # routing stays out of the payload; _meta keeps display identity
            assert "agent" not in env["payload"]
            assert "chat" not in env["payload"]
            assert env["payload"]["_meta"]["from"]["id"] == "SENDER"
        finally:
            seen.close()
            eng.close()

    def test_relay_send_never_stamps(self, tmp_path):
        """General send: the server knows no sender agent/conversation."""
        b, eng, seen = _bind(tmp_path, instance_id="SENDER")
        _publish("SENDER", "MEMBER")
        try:
            res = b._relay_send({"to": "MEMBER", "type": "chat",
                                 "payload": {"text": "oi"}})
            assert res["ok"] is True, res
            env = _spool_envelopes("MEMBER")[0]
            assert "agent" not in env and "chat" not in env
        finally:
            seen.close()
            eng.close()
