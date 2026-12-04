import 'dart:async';
import 'dart:typed_data';

import 'package:flutter/material.dart';

import '../api.dart';

/// Shows what the camera sees, with the worker's detections drawn on it.
/// Fetches the newest annotated frame a few times a second and swaps it in
/// without flicker.
class LiveFrame extends StatefulWidget {
  const LiveFrame({super.key, required this.api, required this.feedId,
      this.interval = const Duration(milliseconds: 250), this.fit = BoxFit.contain});

  final ApiClient api;
  final String feedId;
  final Duration interval;
  final BoxFit fit;

  @override
  State<LiveFrame> createState() => _LiveFrameState();
}

class _LiveFrameState extends State<LiveFrame> {
  Uint8List? _bytes;
  bool _missing = false;
  bool _busy = false;
  Timer? _timer;

  @override
  void initState() {
    super.initState();
    _tick();
    _timer = Timer.periodic(widget.interval, (_) => _tick());
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  Future<void> _tick() async {
    if (_busy) return; // skip a beat rather than pile up requests
    _busy = true;
    try {
      final b = await widget.api.frame(widget.feedId);
      if (!mounted) return;
      setState(() {
        _missing = b == null;
        if (b != null) _bytes = b;
      });
    } catch (_) {
      if (mounted) setState(() => _missing = true);
    } finally {
      _busy = false;
    }
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Container(
      color: Colors.black,
      alignment: Alignment.center,
      child: _bytes == null
          ? Column(mainAxisSize: MainAxisSize.min, children: [
              Icon(_missing ? Icons.videocam_off_outlined : Icons.videocam_outlined,
                  color: scheme.outline),
              const SizedBox(height: 6),
              Text(_missing ? 'No video yet' : 'Connecting…',
                  style: TextStyle(color: scheme.outline, fontSize: 12)),
            ])
          : Stack(fit: StackFit.expand, children: [
              Image.memory(_bytes!, fit: widget.fit, gaplessPlayback: true),
              if (_missing) // frame has expired: the feed stopped
                Container(
                  color: Colors.black54,
                  alignment: Alignment.center,
                  child: const Text('Video paused', style: TextStyle(color: Colors.white70)),
                ),
            ]),
    );
  }
}
