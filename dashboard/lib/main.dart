import 'package:flutter/material.dart';

import 'api.dart';
import 'pages/overview_page.dart';

void main() => runApp(VisionOpsApp(api: ApiClient()));

class VisionOpsApp extends StatelessWidget {
  const VisionOpsApp({super.key, required this.api});

  final ApiClient api;

  @override
  Widget build(BuildContext context) {
    const seed = Color(0xFF2F6FDB);
    return MaterialApp(
      title: 'VisionOps',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(colorSchemeSeed: seed, useMaterial3: true),
      darkTheme: ThemeData(colorSchemeSeed: seed, brightness: Brightness.dark, useMaterial3: true),
      home: OverviewPage(api: api),
    );
  }
}
