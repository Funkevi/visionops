import 'package:flutter/material.dart';

import '../models.dart';

/// Returns a [NewFeed], or null if cancelled.
class AddFeedDialog extends StatefulWidget {
  const AddFeedDialog({super.key});

  @override
  State<AddFeedDialog> createState() => _AddFeedDialogState();
}

class _AddFeedDialogState extends State<AddFeedDialog> {
  final _form = GlobalKey<FormState>();
  final _name = TextEditingController();
  final _url = TextEditingController(text: '0');
  final _classes = TextEditingController(text: 'person, hand, cell phone');
  bool _everything = true;
  double _fps = 10;

  @override
  void dispose() {
    _name.dispose();
    _url.dispose();
    _classes.dispose();
    super.dispose();
  }

  List<String> get _classList =>
      _classes.text.split(',').map((s) => s.trim()).where((s) => s.isNotEmpty).toList();

  String? _required(String? v) => (v == null || v.trim().isEmpty) ? 'Required' : null;

  void _submit() {
    if (!_form.currentState!.validate()) return;
    Navigator.of(context).pop(NewFeed(
      name: _name.text.trim(),
      sourceUrl: _url.text.trim(),
      classes: _everything ? const [] : _classList,
      targetFps: _fps.round(),
    ));
  }

  @override
  Widget build(BuildContext context) {
    final hint = Theme.of(context).textTheme.bodySmall!.copyWith(color: Theme.of(context).colorScheme.outline);
    return AlertDialog(
      title: const Text('Add camera'),
      content: SizedBox(
        width: 460,
        child: Form(
          key: _form,
          child: SingleChildScrollView(
            child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
              TextFormField(
                controller: _name,
                decoration: const InputDecoration(labelText: 'Name', hintText: 'Front desk'),
                validator: _required,
                autofocus: true,
              ),
              TextFormField(
                controller: _url,
                decoration: const InputDecoration(
                  labelText: 'Camera',
                  helperText: '0 = this computer\'s webcam · rtsp://… for an IP camera · or a video file path',
                  helperMaxLines: 2,
                ),
                validator: _required,
              ),
              const SizedBox(height: 20),
              Text('What to detect', style: Theme.of(context).textTheme.labelLarge),
              const SizedBox(height: 8),
              SegmentedButton<bool>(
                segments: const [
                  ButtonSegment(value: true, label: Text('Everything'), icon: Icon(Icons.auto_awesome)),
                  ButtonSegment(value: false, label: Text('Specific things'), icon: Icon(Icons.edit)),
                ],
                selected: {_everything},
                onSelectionChanged: (s) => setState(() => _everything = s.first),
              ),
              const SizedBox(height: 8),
              if (_everything)
                Text('People, vehicles, animals, phones, laptops, cups… the 80 everyday objects the fast model knows.',
                    style: hint)
              else ...[
                TextFormField(
                  controller: _classes,
                  decoration: const InputDecoration(labelText: 'Things to find, comma separated'),
                  validator: (_) => _classList.isEmpty ? 'Name at least one thing' : null,
                  onChanged: (_) => setState(() {}),
                ),
                const SizedBox(height: 6),
                Text('Any word works, e.g. hand, helmet, face, forklift. Words outside the 80 everyday objects use '
                    'an open-vocabulary model, which is slower.', style: hint),
              ],
              const SizedBox(height: 16),
              Row(children: [
                const Text('Target FPS'),
                Expanded(
                  child: Slider(
                    value: _fps,
                    min: 1,
                    max: 30,
                    divisions: 29,
                    label: _fps.round().toString(),
                    onChanged: (v) => setState(() => _fps = v),
                  ),
                ),
                SizedBox(width: 28, child: Text('${_fps.round()}')),
              ]),
            ]),
          ),
        ),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.of(context).pop(), child: const Text('Cancel')),
        FilledButton(onPressed: _submit, child: const Text('Add')),
      ],
    );
  }
}
