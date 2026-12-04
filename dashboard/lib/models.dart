/// Data types returned by the VisionOps API.
library;

Map<String, int> _intMap(Object? raw) => raw is Map
    ? raw.map((k, v) => MapEntry(k as String, (v as num).toInt()))
    : <String, int>{};

double _d(Object? v) => v is num ? v.toDouble() : 0;

class DetectedObject {
  DetectedObject(this.label, this.confidence, this.trackId);

  final String label;
  final double confidence;
  final int? trackId;
}

class LiveUpdate {
  LiveUpdate({required this.feedId, required this.counts, required this.fps,
      required this.latencyMs, required this.ts, this.workerId, this.objects = const []});

  final String feedId;
  final Map<String, int> counts;
  final double fps;
  final double latencyMs;
  final DateTime ts;
  final String? workerId;
  final List<DetectedObject> objects;

  /// Labels currently in view, most numerous first.
  List<MapEntry<String, int>> get ranked =>
      counts.entries.toList()..sort((a, b) => b.value.compareTo(a.value) != 0
          ? b.value.compareTo(a.value)
          : a.key.compareTo(b.key));

  static LiveUpdate? tryParse(Map<String, dynamic> j) {
    if (j['type'] != 'live' || j['feed_id'] is! String) return null;
    return LiveUpdate(
      feedId: j['feed_id'] as String,
      counts: _intMap(j['counts']),
      fps: _d(j['fps']),
      latencyMs: _d(j['latency_ms']),
      ts: DateTime.fromMillisecondsSinceEpoch((_d(j['ts']) * 1000).round()),
      workerId: j['worker_id'] as String?,
      objects: [
        for (final o in (j['objects'] as List? ?? const []))
          if (o is Map && o['label'] is String)
            DetectedObject(o['label'] as String, _d(o['confidence']), (o['track_id'] as num?)?.toInt()),
      ],
    );
  }
}

class FeedStatus {
  FeedStatus({required this.id, required this.name, required this.sourceUrl,
      required this.classes, required this.targetFps, required this.enabled,
      this.workerId, this.workerFps, this.connected, this.live,
      this.avgLatencyMs, this.lastWindow});

  final String id;
  final String name;
  final String sourceUrl;
  /// Empty = detect everything the standard model knows.
  final List<String> classes;
  final int targetFps;
  final bool enabled;
  final String? workerId;

  bool get detectsEverything => classes.isEmpty;
  final double? workerFps;
  final bool? connected;
  LiveUpdate? live;
  final double? avgLatencyMs;
  final DateTime? lastWindow;

  factory FeedStatus.fromJson(Map<String, dynamic> j) {
    final worker = j['worker'] as Map<String, dynamic>?;
    final health = j['health'] as Map<String, dynamic>?;
    final live = j['live'] as Map<String, dynamic>?;
    return FeedStatus(
      id: j['id'] as String,
      name: j['name'] as String,
      sourceUrl: j['source_url'] as String,
      classes: (j['classes'] as List).cast<String>(),
      targetFps: (j['target_fps'] as num).toInt(),
      enabled: j['enabled'] as bool,
      workerId: j['worker_id'] as String?,
      workerFps: worker == null ? null : _d(worker['fps']),
      connected: worker?['connected'] as bool?,
      live: live == null ? null : LiveUpdate.tryParse(live),
      avgLatencyMs: health == null ? null : _d(health['latency_ms']),
      lastWindow: health == null ? null : DateTime.tryParse(health['window_end'] as String),
    );
  }

  /// What the card shows: no worker yet, worker can't reach the camera, or running.
  FeedState get state {
    if (!enabled) return FeedState.disabled;
    if (workerId == null) return FeedState.waiting;
    if (connected == false) return FeedState.offline;
    return FeedState.running;
  }
}

enum FeedState { running, waiting, offline, disabled }

class Overview {
  Overview({required this.feeds, required this.workersAlive, required this.workersBusy});

  final List<FeedStatus> feeds;
  final int workersAlive;
  final int workersBusy;

  factory Overview.fromJson(Map<String, dynamic> j) {
    final w = j['workers'] as Map<String, dynamic>;
    return Overview(
      feeds: (j['feeds'] as List).map((f) => FeedStatus.fromJson(f as Map<String, dynamic>)).toList(),
      workersAlive: (w['alive'] as num).toInt(),
      workersBusy: (w['busy'] as num).toInt(),
    );
  }
}

class SeriesPoint {
  SeriesPoint(this.bucket, this.label, this.peak, this.mean, this.entered);

  final DateTime bucket;
  final String label;
  final int peak;
  final double mean;
  final int entered;

  factory SeriesPoint.fromJson(Map<String, dynamic> j) => SeriesPoint(
        DateTime.parse(j['bucket'] as String),
        j['label'] as String,
        (j['peak'] as num).toInt(),
        _d(j['mean']),
        (j['entered'] as num).toInt(),
      );
}

class NewFeed {
  NewFeed({required this.name, required this.sourceUrl, required this.classes, required this.targetFps});

  final String name;
  final String sourceUrl;
  final List<String> classes;
  final int targetFps;

  Map<String, dynamic> toJson() =>
      {'name': name, 'source_url': sourceUrl, 'classes': classes, 'target_fps': targetFps};
}
