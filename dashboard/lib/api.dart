import 'dart:async';
import 'dart:convert';
import 'dart:math';
import 'dart:typed_data';

import 'package:http/http.dart' as http;
import 'package:web_socket_channel/web_socket_channel.dart';

import 'models.dart';

/// API location. Served behind the same nginx as the API (web build) this is
/// the page's own origin; otherwise pass --dart-define=API_URL=http://host:8000.
Uri apiBase() {
  const fromEnv = String.fromEnvironment('API_URL');
  if (fromEnv.isNotEmpty) return Uri.parse(fromEnv);
  final base = Uri.base;
  if (base.scheme.startsWith('http')) return Uri(scheme: base.scheme, host: base.host, port: base.port);
  return Uri.parse('http://localhost:8000');
}

class ApiException implements Exception {
  ApiException(this.status, this.body);
  final int status;
  final String body;
  @override
  String toString() => 'API error $status: $body';
}

class ApiClient {
  ApiClient({Uri? base, http.Client? client})
      : base = base ?? apiBase(),
        _http = client ?? http.Client();

  final Uri base;
  final http.Client _http;

  Uri _u(String path, [Map<String, String>? q]) => base.replace(path: path, queryParameters: q);

  Future<dynamic> _send(Future<http.Response> req) async {
    final r = await req.timeout(const Duration(seconds: 10));
    if (r.statusCode >= 400) throw ApiException(r.statusCode, r.body);
    return r.body.isEmpty ? null : jsonDecode(r.body);
  }

  static const _json = {'content-type': 'application/json'};

  Future<Overview> overview() async =>
      Overview.fromJson(await _send(_http.get(_u('/api/overview'))) as Map<String, dynamic>);

  Future<void> createFeed(NewFeed f) =>
      _send(_http.post(_u('/api/feeds'), headers: _json, body: jsonEncode(f.toJson())));

  Future<void> setEnabled(String id, bool enabled) =>
      _send(_http.patch(_u('/api/feeds/$id'), headers: _json, body: jsonEncode({'enabled': enabled})));

  Future<void> deleteFeed(String id) => _send(_http.delete(_u('/api/feeds/$id')));

  /// Latest frame with detections drawn on it, or null if the worker has none yet.
  Future<Uint8List?> frame(String id) async {
    final r = await _http.get(_u('/api/feeds/$id/frame.jpg')).timeout(const Duration(seconds: 5));
    return r.statusCode == 200 ? r.bodyBytes : null;
  }

  Future<List<SeriesPoint>> series(String id, {int minutes = 60, int bucketS = 60}) async {
    final body = await _send(_http.get(
        _u('/api/feeds/$id/series', {'minutes': '$minutes', 'bucket_s': '$bucketS'}))) as List;
    return body.map((e) => SeriesPoint.fromJson(e as Map<String, dynamic>)).toList();
  }

  /// Live updates over a WebSocket that reconnects by itself.
  Stream<LiveUpdate> live({String? feedId}) {
    final wsUri = base.replace(
      scheme: base.scheme == 'https' ? 'wss' : 'ws',
      path: '/ws/live',
      queryParameters: feedId == null ? null : {'feed': feedId},
    );
    late StreamController<LiveUpdate> ctrl;
    WebSocketChannel? channel;
    StreamSubscription? sub;
    var closed = false;
    var backoff = 1;

    void connect() {
      if (closed) return;
      channel = WebSocketChannel.connect(wsUri);
      sub = channel!.stream.listen(
        (raw) {
          backoff = 1;
          final msg = LiveUpdate.tryParse(jsonDecode(raw as String) as Map<String, dynamic>);
          if (msg != null) ctrl.add(msg);
        },
        onDone: () {
          if (closed) return;
          final wait = backoff;
          backoff = min(backoff * 2, 30);
          Timer(Duration(seconds: wait), connect);
        },
        onError: (_) {}, // onDone follows and schedules the reconnect
        cancelOnError: false,
      );
    }

    ctrl = StreamController<LiveUpdate>.broadcast(
      onListen: connect,
      onCancel: () async {
        closed = true;
        await sub?.cancel();
        await channel?.sink.close();
      },
    );
    return ctrl.stream;
  }

  void close() => _http.close();
}
