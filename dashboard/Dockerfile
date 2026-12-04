FROM ghcr.io/cirruslabs/flutter:stable AS build
WORKDIR /src
COPY pubspec.yaml pubspec.lock ./
RUN flutter pub get
COPY . .
RUN flutter build web --release

# nginx serves the app and proxies /api and /ws to the API, so the dashboard
# talks to its own origin (no CORS, works behind any ingress).
FROM nginxinc/nginx-unprivileged:1.27-alpine
ENV API_UPSTREAM=api:8000
COPY nginx.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /src/build/web /usr/share/nginx/html
EXPOSE 8080
