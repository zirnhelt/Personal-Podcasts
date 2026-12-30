"""Chirp 3 HD as the default voice: preflight, routing, and an honest disclosure."""

import base64
import copy

import pytest

import podcast_generator as pg
import trace as trace_mod
from config_loader import load_hosts_config, load_podcast_profile

GONE = RuntimeError("Error code: 404 - {'error': {'code': 'model_not_found'}}")
DENIED = RuntimeError("Chirp HTTP 403: Cloud Text-to-Speech API has not been used")
TIMEOUT = RuntimeError("Read timed out")
BROKE = RuntimeError("Error code: 429 - insufficient_quota")


@pytest.fixture(autouse=True)
def _chirp_run(monkeypatch):
    monkeypatch.setattr(pg, "TTS_PROVIDER", "chirp")
    monkeypatch.setattr(pg, "USE_AZURE_TTS", False)
    monkeypatch.setattr(pg, "_tts_provider_pin", None)
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", "/nonexistent.json")
    monkeypatch.setenv("OPENAI_API_KEY", "k")


def _probes(monkeypatch, chirp, openai):
    monkeypatch.setattr(pg, "_probe_chirp", lambda: chirp)
    monkeypatch.setattr(pg, "_probe_openai_tts", lambda: openai)


@pytest.mark.parametrize("chirp,openai,provider", [
    (DENIED, None, "openai"),
    (TIMEOUT, None, "openai"),
    (DENIED, TIMEOUT, "openai"),
    (TIMEOUT, GONE, "chirp"),
    (TIMEOUT, TIMEOUT, "chirp"),
])
def test_preflight_picks_the_provider(monkeypatch, chirp, openai, provider):
    _probes(monkeypatch, chirp, openai)
    pg.preflight_tts()
    assert pg.get_active_tts_provider() == provider


def test_healthy_chirp_never_asks_openai(monkeypatch):
    monkeypatch.setattr(pg, "_probe_chirp", lambda: None)
    monkeypatch.setattr(pg, "_probe_openai_tts", lambda: pytest.fail("asked OpenAI"))
    pg.preflight_tts()
    assert pg.get_active_tts_provider() == "chirp"


@pytest.mark.parametrize("openai,code", [
    (GONE, pg.EXIT_TTS_UNAVAILABLE), (BROKE, pg.EXIT_CREDITS_EXHAUSTED)])
def test_stops_before_spending_when_both_refuse(monkeypatch, openai, code):
    _probes(monkeypatch, DENIED, openai)
    with pytest.raises(SystemExit) as e:
        pg.preflight_tts()
    assert e.value.code == code


def test_missing_google_secret_counts_as_a_refusal(monkeypatch):
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS")
    monkeypatch.setattr(pg, "_probe_openai_tts", lambda: GONE)
    with pytest.raises(SystemExit):
        pg.preflight_tts()


def test_script_only_run_without_any_tts_is_left_alone(monkeypatch):
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS")
    monkeypatch.delenv("OPENAI_API_KEY")
    pg.preflight_tts()


@pytest.mark.parametrize("pin,label", [(None, "Google Chirp TTS"), ("openai", "OpenAI TTS")])
def test_disclosure_names_the_voice_actually_used(monkeypatch, pin, label):
    monkeypatch.setattr(pg, "_tts_provider_pin", pin)
    for stored in (["Claude", "OpenAI TTS"], ["Claude", "Google Chirp TTS"], ["Claude"]):
        profile = copy.deepcopy(load_podcast_profile("sample"))
        profile["trace"]["ai_tools"] = stored
        pg.sync_tts_disclosure(profile)
        assert profile["trace"]["ai_tools"] == ["Claude", label]
        assert label in trace_mod.spoken_disclosure(profile["trace"])
        assert label in pg.build_credits_text(profile)


class _Audio:
    @staticmethod
    def from_file(f, format):
        assert (f.read(), format) == (b"wav", "wav")
        return _Audio()

    def export(self, f, **kwargs):
        f.write(b"mp3")


def test_segment_goes_to_chirp_with_the_hosts_voice_and_speed(monkeypatch, tmp_path):
    sent = {}

    def post(url, headers, json, timeout):
        sent.update(json, url=url)
        return type("R", (), {"status_code": 200, "json": staticmethod(
            lambda: {"audioContent": base64.b64encode(b"wav").decode()})})()

    monkeypatch.setattr(pg, "_google_access_token", lambda: "t")
    monkeypatch.setattr(pg.requests, "post", post)
    monkeypatch.setattr(pg, "AudioSegment", _Audio)
    monkeypatch.setattr(pg, "get_openai_client", lambda: pytest.fail("used OpenAI"))
    out = tmp_path / "x.mp3"
    pg.generate_tts_for_segment("Quesnel says hi.", "casey", str(out))
    assert out.read_bytes() == b"mp3"
    assert sent["url"] == pg.CHIRP_TTS_URL
    assert sent["input"]["text"] == "Kwenell says hi."
    assert sent["voice"]["name"] == "en-US-Chirp3-HD-Iapetus"
    assert sent["audioConfig"]["speakingRate"] == 1.1


def test_chirp_http_error_carries_googles_text(monkeypatch):
    monkeypatch.setattr(pg, "_google_access_token", lambda: "t")
    monkeypatch.setattr(pg.requests, "post", lambda *a, **k: type(
        "R", (), {"status_code": 403, "text": "API has not\n been used"})())
    with pytest.raises(RuntimeError, match="Chirp HTTP 403: API has not been used"):
        pg._chirp_synthesize("Hi.", "Leda", 1.0)


def test_every_host_has_a_chirp_voice():
    assert {k: v["chirp_voice"] for k, v in load_hosts_config().items()} == {
        "riley": "Leda", "casey": "Iapetus"}
