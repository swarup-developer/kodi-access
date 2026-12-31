import json
import time

from audio_ducker import (
    AudioDucker,
    cosine_curve,
    estimate_speech_duration,
)


def _wait_until(pred, timeout=1.5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return True
        time.sleep(0.01)
    return False


def test_cosine_curve_is_smooth_and_monotonic():
    down = cosine_curve(80, 36, 8)
    assert down[-1] == 36
    assert len(down) >= 5
    # Strictly non-increasing and eased (small initial step, larger middle step)
    assert all(a >= b for a, b in zip(down, down[1:]))

    up = cosine_curve(36, 80, 14)
    assert up[-1] == 80
    assert len(up) >= 8
    assert all(a <= b for a, b in zip(up, up[1:]))


def test_estimate_speech_duration_scales_with_length_and_rate():
    short = estimate_speech_duration("Hi", speech_rate=0)
    long = estimate_speech_duration(" ".join(["word"] * 18), speech_rate=0)
    fast = estimate_speech_duration(" ".join(["word"] * 18), speech_rate=80)
    assert long > short
    assert fast < long


def test_ducker_fades_down_holds_and_fades_up_smoothly():
    volumes = []
    cur_vol = [80]

    def fake_rpc(raw_req: str) -> str:
        req = json.loads(raw_req)
        if req["method"] == "Application.GetProperties":
            return json.dumps({"result": {"volume": cur_vol[0], "muted": False}})
        if req["method"] == "Application.SetVolume":
            v = req["params"]["volume"]
            cur_vol[0] = v
            volumes.append(v)
            return json.dumps({"result": v})
        return json.dumps({"result": {}})

    ducker = AudioDucker(
        enabled=True,
        preset="balanced",  # 45% of 80 = 36
        attack_sec=0.04,
        release_sec=0.08,
        executor=fake_rpc,
        is_playing_fn=lambda: True,
        sleep_fn=lambda s: None,
    )
    try:
        ducker.notify_speech("Hello", duration_sec=0.25)
        assert _wait_until(lambda: ducker.is_ducked)
        assert _wait_until(lambda: cur_vol[0] == 36)
        assert len(volumes) >= 4  # smooth ramp, NOT a single abrupt jump!

        # Release and wait for smooth swell back up to exact original volume 80
        ducker.release_now()
        assert _wait_until(lambda: not ducker.is_ducked)
        assert cur_vol[0] == 80
        assert volumes[-1] == 80
    finally:
        ducker.close()


def test_ducker_respects_manual_user_volume_change():
    cur_vol = [80]

    def fake_rpc(raw_req: str) -> str:
        req = json.loads(raw_req)
        if req["method"] == "Application.GetProperties":
            return json.dumps({"result": {"volume": cur_vol[0], "muted": False}})
        if req["method"] == "Application.SetVolume":
            cur_vol[0] = req["params"]["volume"]
            return json.dumps({"result": cur_vol[0]})
        return json.dumps({"result": {}})

    ducker = AudioDucker(
        enabled=True,
        preset="balanced",
        attack_sec=0.04,
        release_sec=0.08,
        executor=fake_rpc,
        is_playing_fn=lambda: True,
        sleep_fn=lambda s: None,
    )
    try:
        ducker.notify_speech("Testing", duration_sec=0.4)
        assert _wait_until(lambda: ducker.is_ducked and cur_vol[0] == 36)
        # User manually raises volume while ducked
        cur_vol[0] = 95
        ducker.release_now()
        assert _wait_until(lambda: not ducker.is_ducked)
        # Must NOT snap back to 80!
        assert cur_vol[0] == 95
    finally:
        ducker.close()


def test_ducker_skips_when_not_playing():
    calls = []

    def fake_rpc(raw_req: str) -> str:
        calls.append(raw_req)
        return json.dumps({"result": {}})

    ducker = AudioDucker(
        enabled=True,
        preset="balanced",
        executor=fake_rpc,
        is_playing_fn=lambda: False,
        sleep_fn=lambda s: None,
    )
    try:
        ducker.notify_speech("Menu item", duration_sec=0.25)
        time.sleep(0.08)
        assert calls == []
        assert ducker.is_ducked is False
    finally:
        ducker.close()
