from visionops_worker.aggregator import Aggregator
from visionops_worker.detector import Detection


def det(label, track=None):
    return Detection(label, 0.9, (0, 0, 1, 1), track)


def test_window_stays_open_until_interval():
    agg = Aggregator("cam1", "w1", interval_s=5, now=100.0)
    agg.add([det("person")], 10, now=101)
    assert agg.flush(now=104.9) is None


def test_peak_mean_and_latency():
    agg = Aggregator("cam1", "w1", interval_s=5, now=100.0)
    assert agg.add([det("person"), det("person"), det("car")], 20, now=101) == {"person": 2, "car": 1}
    agg.add([det("person")], 40, dropped=3, now=102)
    out = agg.flush(now=105)
    assert out["frames"] == 2
    assert out["dropped"] == 3
    assert out["latency_ms"] == 30
    assert out["fps"] == 0.4
    assert out["classes"]["person"] == {"peak": 2, "mean": 1.5, "entered": 0}
    assert out["classes"]["car"] == {"peak": 1, "mean": 0.5, "entered": 0}


def test_entered_counts_each_track_once_across_windows():
    agg = Aggregator("cam1", "w1", interval_s=5, now=0.0)
    agg.add([det("car", 1), det("car", 2)], 5, now=1)
    agg.add([det("car", 1), det("car", 2)], 5, now=2)
    assert agg.flush(now=5)["classes"]["car"]["entered"] == 2
    agg.add([det("car", 2), det("car", 3)], 5, now=6)
    assert agg.flush(now=10)["classes"]["car"]["entered"] == 1


def test_stale_tracks_are_forgotten():
    agg = Aggregator("cam1", "w1", interval_s=5, track_ttl_s=10, now=0.0)
    agg.add([det("car", 7)], 5, now=1)
    agg.flush(now=5)
    agg.add([det("bus")], 5, now=20)
    agg.flush(now=25)  # prunes track 7 (last seen at t=1)
    agg.add([det("car", 7)], 5, now=26)
    assert agg.flush(now=30)["classes"]["car"]["entered"] == 1


def test_empty_window_yields_nothing_and_force_flushes():
    agg = Aggregator("cam1", "w1", interval_s=5, now=0.0)
    assert agg.flush(now=10) is None
    agg.add([], 5, now=11)
    out = agg.flush(now=12, force=True)
    assert out["frames"] == 1 and out["classes"] == {}
