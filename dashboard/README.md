# VisionOps dashboard

Flutter app (web, Windows, Android) that shows each camera's live annotated video, what is detected right now, and counts over time.

```powershell
flutter pub get
flutter test
flutter build web          # served by nginx (Dockerfile) or by tools/devstack.py
flutter run -d windows --dart-define=API_URL=http://localhost:8000
```

When served as a web build, the app talks to its own origin, where nginx proxies `/api` and `/ws` to the API. Elsewhere, pass `API_URL`.
