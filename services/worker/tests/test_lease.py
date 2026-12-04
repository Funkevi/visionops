from visionops_worker.feeds import Feed
from visionops_worker.keys import LEASE_PREFIX
from visionops_worker.lease import FeedLeaser

FEEDS = [Feed("a", "A", "rtsp://a"), Feed("b", "B", "rtsp://b"), Feed("c", "C", "rtsp://c", enabled=False)]


def test_each_feed_has_one_owner(r):
    w1, w2, w3 = (FeedLeaser(r, f"w{i}", 15) for i in (1, 2, 3))
    got = {w1.try_claim(FEEDS).id, w2.try_claim(FEEDS).id}
    assert got == {"a", "b"}
    assert w3.try_claim(FEEDS) is None  # c is disabled, a and b are taken


def test_only_owner_can_renew_or_release(r):
    owner, other = FeedLeaser(r, "owner", 15), FeedLeaser(r, "other", 15)
    feed = owner.try_claim(FEEDS[:1])
    assert not other.renew(feed.id)
    assert not other.release(feed.id)
    assert r.get(LEASE_PREFIX + "a") == "owner"
    assert owner.renew(feed.id)
    assert owner.release(feed.id)
    assert other.try_claim(FEEDS[:1]).id == "a"


def test_expired_lease_can_be_taken_over(r):
    dead, alive = FeedLeaser(r, "dead", 15), FeedLeaser(r, "alive", 15)
    dead.try_claim(FEEDS[:1])
    r.delete(LEASE_PREFIX + "a")  # what TTL expiry does
    assert alive.try_claim(FEEDS[:1]).id == "a"
    assert not dead.renew("a")
