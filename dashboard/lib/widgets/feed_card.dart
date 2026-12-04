import 'package:flutter/material.dart';

import '../api.dart';
import '../models.dart';
import 'live_frame.dart';

class FeedCard extends StatelessWidget {
  const FeedCard({super.key, required this.feed, this.api, this.onTap});

  final FeedStatus feed;

  /// When given, the card shows the live annotated video.
  final ApiClient? api;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final live = feed.live;
    final fps = live?.fps ?? feed.workerFps;

    return Card(
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: onTap,
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          if (api != null)
            Expanded(
              child: feed.state == FeedState.running
                  ? LiveFrame(api: api!, feedId: feed.id, fit: BoxFit.cover)
                  : Container(color: Colors.black),
            ),
          Padding(
            padding: const EdgeInsets.fromLTRB(14, 10, 14, 12),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Row(children: [
                Expanded(
                  child: Text(feed.name, style: theme.textTheme.titleMedium, overflow: TextOverflow.ellipsis),
                ),
                StateChip(state: feed.state),
              ]),
              const SizedBox(height: 8),
              SizedBox(height: 28, child: DetectedChips(feed: feed, max: 4)),
              const SizedBox(height: 6),
              DefaultTextStyle(
                style: theme.textTheme.bodySmall!.copyWith(color: theme.colorScheme.onSurfaceVariant),
                child: Row(children: [
                  Text(fps == null ? '— fps' : '${fps.toStringAsFixed(1)} / ${feed.targetFps} fps'),
                  const SizedBox(width: 12),
                  if (live != null) Text('${live.latencyMs.toStringAsFixed(0)} ms'),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Text(feed.detectsEverything ? 'Detecting everything' : feed.classes.join(', '),
                        textAlign: TextAlign.end, overflow: TextOverflow.ellipsis, maxLines: 1),
                  ),
                ]),
              ),
            ]),
          ),
        ]),
      ),
    );
  }
}

/// "3 person · 1 car · 2 hand" as chips: whatever the model sees right now.
class DetectedChips extends StatelessWidget {
  const DetectedChips({super.key, required this.feed, this.max = 12, this.wrap = false});

  final FeedStatus feed;
  final int max;
  final bool wrap;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final live = feed.live;
    if (live == null) {
      return Align(
        alignment: Alignment.centerLeft,
        child: Text('–', style: theme.textTheme.bodyMedium),
      );
    }
    var ranked = live.ranked;
    // For a fixed list, also show what is *not* in view (as 0).
    if (!feed.detectsEverything) {
      ranked = [
        ...ranked,
        for (final c in feed.classes)
          if (!live.counts.containsKey(c)) MapEntry(c, 0),
      ];
    }
    if (ranked.isEmpty) {
      return Align(
        alignment: Alignment.centerLeft,
        child: Text('Nothing detected', style: theme.textTheme.bodyMedium!.copyWith(color: theme.colorScheme.outline)),
      );
    }
    final chips = [
      for (final e in ranked.take(max))
        Chip(
          visualDensity: VisualDensity.compact,
          materialTapTargetSize: MaterialTapTargetSize.shrinkWrap,
          padding: EdgeInsets.zero,
          label: Text('${e.value} ${e.key}',
              style: const TextStyle(fontFeatures: [FontFeature.tabularFigures()])),
        ),
      if (ranked.length > max) Chip(visualDensity: VisualDensity.compact, label: Text('+${ranked.length - max}')),
    ];
    if (wrap) return Wrap(spacing: 6, runSpacing: 6, children: chips);
    return ListView(scrollDirection: Axis.horizontal, children: [
      for (final c in chips) Padding(padding: const EdgeInsets.only(right: 6), child: c),
    ]);
  }
}

class StateChip extends StatelessWidget {
  const StateChip({super.key, required this.state});

  final FeedState state;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final (text, color, icon) = switch (state) {
      FeedState.running => ('Live', Colors.green.shade600, Icons.circle),
      FeedState.waiting => ('Waiting for worker', scheme.tertiary, Icons.hourglass_empty),
      FeedState.offline => ('Camera offline', scheme.error, Icons.videocam_off),
      FeedState.disabled => ('Paused', scheme.outline, Icons.pause),
    };
    return Row(mainAxisSize: MainAxisSize.min, children: [
      Icon(icon, size: 12, color: color),
      const SizedBox(width: 4),
      Text(text, style: Theme.of(context).textTheme.labelSmall!.copyWith(color: color)),
    ]);
  }
}
