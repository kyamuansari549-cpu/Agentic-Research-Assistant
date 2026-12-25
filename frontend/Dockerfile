FROM node:22-alpine AS build
ARG VITE_API_BASE=http://localhost:8000
RUN --mount=type=secret,id=build_ca --mount=type=bind,target=/src,rw \
    if [ -f /run/secrets/build_ca ]; then export NODE_EXTRA_CA_CERTS=/run/secrets/build_ca; fi; \
    cd /src && npm ci && npm run typecheck && npm run build && cp -r dist /dist
FROM nginx:alpine
COPY --from=build /dist /usr/share/nginx/html
