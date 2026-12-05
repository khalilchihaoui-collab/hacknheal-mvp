"""Optional clinician-summary LLM: polish only, deterministic on every failure."""
import json

from spa import doctor, doctor_llm
from spa.models import LLMResponse
from spa.synth import generate


class FakeLLM:
    name = "openai-compat:test"

    def __init__(self, content):
        self.content = content
        self.calls = []

    def complete(self, messages, tools=None, json_mode=False):
        self.calls.append(messages)
        return LLMResponse(content=self.content)


class MockSpy:
    name = "mock"

    def __init__(self):
        self.calls = 0

    def complete(self, *args, **kwargs):
        self.calls += 1
        raise AssertionError("the mock model must never be called")


def make_case():
    entries = generate("pem", 0)
    card = doctor.build_card(
        entries, [], [],
        {"display_name": "Ali", "age": 41, "diabetes_type": "type1", "weight_kg": 70},
    )
    reply = doctor.ask("Bonjour", entries, card, {})
    return entries, card, reply


def summary_text(reply):
    block = next(b for b in reply["blocks"] if b["type"] == "summary" and b.get("text"))
    return block["text"]


def test_mock_model_is_skipped_without_a_call():
    entries, card, reply = make_case()
    llm = MockSpy()

    out = doctor_llm.enhance_reply("Bonjour", reply, entries, card, llm)

    assert out is reply
    assert llm.calls == 0


def test_valid_summary_is_rewritten_and_payload_is_deidentified():
    entries, card, reply = make_case()
    date = entries[-1].date.isoformat()
    days = card["period"]["days_logged"]
    text = f"Sur {days} jours documentés, le dernier point est daté du {{{{D:{date}}}}}."
    llm = FakeLLM(text)

    out = doctor_llm.enhance_reply("Bonjour", reply, entries, card, llm)

    assert out["mode"] == "llm"
    assert summary_text(out) == text
    assert [b["type"] for b in out["blocks"]] == [b["type"] for b in reply["blocks"]]
    assert len(llm.calls) == 1

    payload = doctor_llm.build_payload(card, entries)
    assert len(payload["entries"]) == 8
    assert "patient" not in payload["card"]
    assert "Ali" not in json.dumps(payload, ensure_ascii=False)
    assert all("attachments" not in row and "raw_text" not in row for row in payload["entries"])
    assert "attachment_id" not in json.dumps(payload)


def test_unsafe_advice_falls_back_to_deterministic_reply():
    entries, card, reply = make_case()
    llm = FakeLLM("Vous devriez arrêter l'insuline et modifier la dose.")

    out = doctor_llm.enhance_reply("Bonjour", reply, entries, card, llm)

    assert out is reply
    assert out["mode"] == "déterministe"
    assert len(llm.calls) == 1


def test_bad_or_literal_date_falls_back():
    entries, card, reply = make_case()
    # A token for a date the model never received, then a literal date outside a token.
    for bad in (
        "Le point est daté du {{D:2099-01-01}}.",
        "Le point est daté du 2099-01-01.",
    ):
        llm = FakeLLM(bad)
        out = doctor_llm.enhance_reply("Bonjour", reply, entries, card, llm)
        assert out is reply, bad
        assert out["mode"] == "déterministe"


def test_refusal_never_reaches_the_model():
    entries, card, _ = make_case()
    reply = doctor.ask("Faut-il augmenter la dose ?", entries, card, {})
    assert reply["safety"]["refusal"] == "dose"
    assert any(b["type"] == "refusal" for b in reply["blocks"])
    llm = FakeLLM("Cette phrase ne doit jamais partir.")

    out = doctor_llm.enhance_reply("Faut-il augmenter la dose ?", reply, entries, card, llm)

    assert out is reply
    assert llm.calls == []
