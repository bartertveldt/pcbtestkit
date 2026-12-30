# Built with the repository's mip/ folder as the context.
FROM node:22-alpine AS build
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM nginx:1.27-alpine
COPY infra/web/nginx.conf /etc/nginx/nginx.conf
COPY --from=build /src/dist /usr/share/nginx/html
EXPOSE 8443
HEALTHCHECK --interval=10s --timeout=3s --retries=5 CMD wget -q --no-check-certificate -O /dev/null https://127.0.0.1:8443/ || exit 1
