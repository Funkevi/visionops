import 'dart:async';
import 'dart:math';

import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';

import '../api.dart';
import '../models.dart';
import '../widgets/feed_card.dart';
import '../widgets/live_frame.dart';

class FeedDetailPage extends StatefulWidget {
  const FeedDetailPage({super.key, required this.api, required this.feed});

  final ApiClient api;
  final FeedStatus feed;

  @override
  State<FeedDetailPage> createState() => _FeedDetailPageState();
}

enum _Metric { peak, entered }

class _FeedDetailPageState extends State<FeedDetailPage> {
  List<SeriesPoint>? _series;
  LiveUpdate? _live;
  StreamSubscription<LiveUpdate>? _sub;
  Timer? _poll;
  int _minutes = 60;
  _Metric _metric = _Metric.peak;
  late bool _enabled = widget.feed.enabled;

  @override
  void initState() {
    super.initState();
    _live = widget.feed.live;
    _load();
    _poll = Timer.periodic(const Duration(seconds: 15), (_) => _load());
    _sub = widget.api.live(feedId: widget.feed.id).listen((u) => setState(() => _live = widget.feed.live = u));
  }

  @override
  void dispose() {
    _poll?.cancel();
    _sub?.cancel();
    super.dispose();
  }

  int get _bucketS => switch (_minutes) { <= 60 => 60, <= 360 => 300, _ => 1800 };

  Future<void> _load() async {
    try {
      final s = await widget.api.series(widget.feed.id, minutes: _minutes, bucketS: _bucketS);
      if (mounted) setState(() => _series = s);
    } catch (_) {
      // keep showing the last chart; the overview page reports connectivity
    }
  }

  Future<void> _toggle() async {
    await widget.api.setEnabled(widget.feed.id, !_enabled);
    setState(() => _enabled = !_enabled);
  }

  Future<void> _delete() async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (c) => AlertDialog(
        title: Text('Remove ${widget.feed.name}?'),
        content: const Text('Its stored counts are deleted too.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(c, true), child: const Text('Remove')),
        ],
      ),
    );
    if (ok != true) return;
    await widget.api.deleteFeed(widget.feed.id);
    if (mounted) Navigator.of(context).pop();
  }

  @override
  Widget build(BuildContext context) {
    final f = widget.feed;
    final theme = Theme.of(context);
    return Scaffold(
      appBar: AppBar(
        title: Text(f.name),
        actions: [
          IconButton(
            tooltip: _enabled ? 'Pause' : 'Resume',
            icon: Icon(_enabled ? Icons.pause : Icons.play_arrow),
            onPressed: _toggle,
          ),
          IconButton(tooltip: 'Remove', icon: const Icon(Icons.delete_outline), onPressed: _delete),
        ],
      ),
      body: ListView(padding: const EdgeInsets.all(16), children: [
        Text('${f.sourceUrl} · ${f.detectsEverything ? 'detecting everything' : 'looking for ${f.classes.join(', ')}'}',
            style: theme.textTheme.bodySmall),
        const SizedBox(height: 12),
        LayoutBuilder(builder: (context, c) {
          final video = ClipRRect(
            borderRadius: BorderRadius.circular(12),
            child: AspectRatio(aspectRatio: 4 / 3, child: LiveFrame(api: widget.api, feedId: f.id)),
          );
          final side = _NowPanel(live: _live, feed: f);
          if (c.maxWidth < 900) return Column(children: [video, const SizedBox(height: 16), side]);
          return Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Expanded(flex: 3, child: video),
            const SizedBox(width: 20),
            Expanded(flex: 2, child: side),
          ]);
        }),
        const SizedBox(height: 24),
        Row(children: [
          SegmentedButton<_Metric>(
            segments: const [
              ButtonSegment(value: _Metric.peak, label: Text('Peak in view')),
              ButtonSegment(value: _Metric.entered, label: Text('Passed by')),
            ],
            selected: {_metric},
            onSelectionChanged: (s) => setState(() => _metric = s.first),
          ),
          const Spacer(),
          DropdownButton<int>(
            value: _minutes,
            items: const [
              DropdownMenuItem(value: 60, child: Text('1 hour')),
              DropdownMenuItem(value: 360, child: Text('6 hours')),
              DropdownMenuItem(value: 1440, child: Text('24 hours')),
            ],
            onChanged: (v) {
              setState(() {
                _minutes = v!;
                _series = null;
              });
              _load();
            },
          ),
        ]),
        const SizedBox(height: 16),
        SizedBox(height: 300, child: _chart(context)),
      ]),
    );
  }

  Widget _chart(BuildContext context) {
    final series = _series;
    if (series == null) return const Center(child: CircularProgressIndicator());
    if (series.isEmpty) return const Center(child: Text('No data in this period yet'));

    final palette = [
      Theme.of(context).colorScheme.primary,
      Colors.orange.shade700,
      Colors.teal.shade500,
      Colors.purple.shade400,
      Colors.red.shade400,
      Colors.lime.shade700,
    ];
    // Chart whatever was actually seen, busiest first (top 6 keeps it readable).
    final busiest = <String, int>{};
    for (final p in series) {
      busiest[p.label] = max(busiest[p.label] ?? 0, p.peak);
    }
    final labels = (busiest.keys.toList()..sort((a, b) => busiest[b]!.compareTo(busiest[a]!))).take(6).toList();
    // x axis = minutes since the start of the selected period, so the chart
    // always spans the whole period even when data only just started.
    final t0 = DateTime.now().subtract(Duration(minutes: _minutes)).millisecondsSinceEpoch;
    double x(DateTime t) => (t.millisecondsSinceEpoch - t0) / 60000;

    final bars = <LineChartBarData>[];
    for (final (i, label) in labels.indexed) {
      final pts = series.where((p) => p.label == label).map((p) =>
          FlSpot(x(p.bucket), (_metric == _Metric.peak ? p.peak : p.entered).toDouble())).toList();
      if (pts.isEmpty) continue;
      bars.add(LineChartBarData(
        spots: pts,
        color: palette[i % palette.length],
        barWidth: 2,
        isCurved: false,
        dotData: FlDotData(show: pts.length < 20), // a lone point would otherwise be invisible
      ));
    }

    return Column(children: [
      Expanded(
        child: LineChart(LineChartData(
          lineBarsData: bars,
          minX: 0,
          maxX: _minutes.toDouble(),
          minY: 0,
          gridData: const FlGridData(drawVerticalLine: false),
          borderData: FlBorderData(show: false),
          titlesData: FlTitlesData(
            topTitles: const AxisTitles(),
            rightTitles: const AxisTitles(),
            leftTitles: const AxisTitles(sideTitles: SideTitles(showTitles: true, reservedSize: 36)),
            bottomTitles: AxisTitles(
              sideTitles: SideTitles(
                showTitles: true,
                reservedSize: 28,
                interval: _minutes / 6,
                getTitlesWidget: (v, meta) {
                  final t = DateTime.fromMillisecondsSinceEpoch(t0 + (v * 60000).round()).toLocal();
                  return Padding(
                    padding: const EdgeInsets.only(top: 6),
                    child: Text('${t.hour.toString().padLeft(2, '0')}:${t.minute.toString().padLeft(2, '0')}',
                        style: const TextStyle(fontSize: 11)),
                  );
                },
              ),
            ),
          ),
        )),
      ),
      const SizedBox(height: 8),
      Wrap(spacing: 16, children: [
        for (final (i, label) in labels.indexed)
          Row(mainAxisSize: MainAxisSize.min, children: [
            Container(width: 12, height: 3, color: palette[i % palette.length]),
            const SizedBox(width: 6),
            Text(label),
          ]),
      ]),
    ]);
  }
}

/// What the model sees right now: counts per label and each object found.
class _NowPanel extends StatelessWidget {
  const _NowPanel({required this.live, required this.feed});

  final LiveUpdate? live;
  final FeedStatus feed;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final l = live;
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Wrap(spacing: 28, runSpacing: 8, children: [
        _Stat(label: 'objects in view', value: l == null ? '–' : '${l.objects.length}'),
        _Stat(label: 'fps', value: l == null ? '–' : l.fps.toStringAsFixed(1)),
        _Stat(label: 'inference', value: l == null ? '–' : '${l.latencyMs.toStringAsFixed(0)} ms'),
      ]),
      const SizedBox(height: 16),
      Text('Detected now', style: t.titleSmall),
      const SizedBox(height: 8),
      DetectedChips(feed: feed, wrap: true),
      const SizedBox(height: 16),
      if (l != null && l.objects.isNotEmpty) ...[
        Text('Objects', style: t.titleSmall),
        const SizedBox(height: 4),
        ConstrainedBox(
          constraints: const BoxConstraints(maxHeight: 260),
          child: ListView(shrinkWrap: true, children: [
            for (final o in l.objects)
              ListTile(
                dense: true,
                visualDensity: VisualDensity.compact,
                contentPadding: EdgeInsets.zero,
                title: Text(o.label),
                subtitle: o.trackId == null ? null : Text('track #${o.trackId}'),
                trailing: SizedBox(
                  width: 110,
                  child: Row(children: [
                    Expanded(child: LinearProgressIndicator(value: o.confidence, minHeight: 6,
                        borderRadius: BorderRadius.circular(3))),
                    const SizedBox(width: 8),
                    Text('${(o.confidence * 100).round()}%'),
                  ]),
                ),
              ),
          ]),
        ),
      ],
    ]);
  }
}

class _Stat extends StatelessWidget {
  const _Stat({required this.label, required this.value});

  final String label;
  final String value;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text(value, style: t.headlineSmall),
      Text(label, style: t.labelMedium),
    ]);
  }
}
