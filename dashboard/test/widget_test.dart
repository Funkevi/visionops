import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:visionops_dashboard/api.dart';
import 'package:visionops_dashboard/models.dart';
import 'package:visionops_dashboard/widgets/feed_card.dart';

const overviewJson = '''
{"feeds": [
  {"id": "feed-1", "name": "North gate", "source_url": "rtsp://cam/1", "classes": ["car", "person"],
   "target_fps": 25, "enabled": true, "created_at": "2026-12-01T10:00:00Z", "updated_at": "2026-12-01T10:00:00Z",
   "worker_id": "worker-abc", "worker": {"worker_id": "worker-abc", "status": "busy", "fps": 24.6, "connected": true},
   "live": {"type": "live", "feed_id": "feed-1", "ts": 1764583200.5, "counts": {"person": 3}, "fps": 24.6, "latency_ms": 38.2,
            "objects": [{"label": "person", "confidence": 0.91, "track_id": 4}]},
   "health": {"window_end": "2026-12-01T10:00:05Z", "worker_id": "worker-abc", "fps": 24.1, "latency_ms": 39.0, "dropped": 2}},
  {"id": "feed-2", "name": "Lobby", "source_url": "0", "classes": [],
   "target_fps": 10, "enabled": true, "created_at": "2026-12-01T10:00:00Z", "updated_at": "2026-12-01T10:00:00Z",
   "worker_id": null, "worker": null, "live": null, "health": null}
 ],
 "workers": {"alive": 1, "busy": 1}, "server_time": "2026-12-01T10:00:06Z"}
''';

void main() {
  test('overview parses feeds, workers and live state', () {
    final o = Overview.fromJson(jsonDecode(overviewJson) as Map<String, dynamic>);
    expect(o.workersBusy, 1);
    expect(o.feeds.first.state, FeedState.running);
    expect(o.feeds.first.live!.counts, {'person': 3});
    expect(o.feeds.last.state, FeedState.waiting);
    expect(o.feeds.first.live!.objects.single.trackId, 4);
    expect(o.feeds.last.detectsEverything, isTrue);
  });

  test('live messages other than counts are ignored', () {
    expect(LiveUpdate.tryParse({'type': 'ping'}), isNull);
  });

  test('api client talks to /api/overview and sends JSON', () async {
    final seen = <http.Request>[];
    final client = MockClient((req) async {
      seen.add(req);
      return req.url.path == '/api/overview'
          ? http.Response(overviewJson, 200)
          : http.Response('{}', 201);
    });
    final api = ApiClient(base: Uri.parse('http://api.test'), client: client);
    expect((await api.overview()).feeds, hasLength(2));
    await api.createFeed(NewFeed(name: 'x', sourceUrl: 'rtsp://x', classes: ['car'], targetFps: 5));
    expect(jsonDecode(seen.last.body)['classes'], ['car']);
  });

  testWidgets('feed card shows live counts and state', (tester) async {
    final o = Overview.fromJson(jsonDecode(overviewJson) as Map<String, dynamic>);
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(body: Row(children: [
        SizedBox(width: 340, height: 170, child: FeedCard(feed: o.feeds[0])),
        SizedBox(width: 340, height: 170, child: FeedCard(feed: o.feeds[1])),
      ])),
    ));
    expect(find.text('North gate'), findsOneWidget);
    expect(find.text('3 person'), findsOneWidget);
    expect(find.text('0 car'), findsOneWidget); // asked for, none in view
    expect(find.text('Live'), findsOneWidget);
    expect(find.text('Waiting for worker'), findsOneWidget);
  });
}
