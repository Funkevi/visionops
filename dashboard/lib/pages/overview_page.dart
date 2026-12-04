import 'dart:async';

import 'package:flutter/material.dart';

import '../api.dart';
import '../models.dart';
import '../widgets/add_feed_dialog.dart';
import '../widgets/feed_card.dart';
import 'feed_detail_page.dart';

class OverviewPage extends StatefulWidget {
  const OverviewPage({super.key, required this.api});

  final ApiClient api;

  @override
  State<OverviewPage> createState() => _OverviewPageState();
}

class _OverviewPageState extends State<OverviewPage> {
  Overview? _overview;
  Object? _error;
  StreamSubscription<LiveUpdate>? _live;
  Timer? _poll;

  @override
  void initState() {
    super.initState();
    _refresh();
    // Counts arrive over the WebSocket; worker assignment and health change
    // slowly, so poll those.
    _poll = Timer.periodic(const Duration(seconds: 5), (_) => _refresh());
    _live = widget.api.live().listen(_onLive);
  }

  @override
  void dispose() {
    _poll?.cancel();
    _live?.cancel();
    super.dispose();
  }

  Future<void> _refresh() async {
    try {
      final o = await widget.api.overview();
      final previous = {for (final f in _overview?.feeds ?? <FeedStatus>[]) f.id: f.live};
      for (final f in o.feeds) {
        final prev = previous[f.id];
        if (prev != null && (f.live == null || prev.ts.isAfter(f.live!.ts))) f.live = prev;
      }
      if (mounted) {
        setState(() {
          _overview = o;
          _error = null;
        });
      }
    } catch (e) {
      if (mounted) setState(() => _error = e);
    }
  }

  void _onLive(LiveUpdate u) {
    final feeds = _overview?.feeds;
    if (feeds == null) return;
    for (final f in feeds) {
      if (f.id == u.feedId) {
        setState(() => f.live = u);
        return;
      }
    }
  }

  Future<void> _add() async {
    final feed = await showDialog<NewFeed>(context: context, builder: (_) => const AddFeedDialog());
    if (feed == null) return;
    try {
      await widget.api.createFeed(feed);
      await _refresh();
    } catch (e) {
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Could not add: $e')));
    }
  }

  @override
  Widget build(BuildContext context) {
    final o = _overview;
    return Scaffold(
      appBar: AppBar(
        title: const Text('VisionOps'),
        actions: [
          if (o != null)
            Padding(
              padding: const EdgeInsets.only(right: 16),
              child: Center(
                child: Text('${o.feeds.where((f) => f.enabled).length} feeds · '
                    '${o.workersBusy}/${o.workersAlive} workers busy'),
              ),
            ),
        ],
      ),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: _add,
        icon: const Icon(Icons.add),
        label: const Text('Add camera'),
      ),
      body: Column(children: [
        if (_error != null)
          MaterialBanner(
            content: Text('Cannot reach the API: $_error'),
            actions: [TextButton(onPressed: _refresh, child: const Text('Retry'))],
          ),
        Expanded(child: _body(o)),
      ]),
    );
  }

  Widget _body(Overview? o) {
    if (o == null) {
      return _error == null ? const Center(child: CircularProgressIndicator()) : const SizedBox();
    }
    if (o.feeds.isEmpty) {
      return const Center(child: Text('No cameras yet. Add one to start detecting.'));
    }
    return GridView.builder(
      padding: const EdgeInsets.fromLTRB(16, 16, 16, 96),
      gridDelegate: const SliverGridDelegateWithMaxCrossAxisExtent(
          maxCrossAxisExtent: 460, mainAxisExtent: 360, crossAxisSpacing: 12, mainAxisSpacing: 12),
      itemCount: o.feeds.length,
      itemBuilder: (context, i) {
        final f = o.feeds[i];
        return FeedCard(
          feed: f,
          api: widget.api,
          onTap: () async {
            await Navigator.of(context)
                .push(MaterialPageRoute(builder: (_) => FeedDetailPage(api: widget.api, feed: f)));
            _refresh();
          },
        );
      },
    );
  }
}
