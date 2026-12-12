# syntax=docker/dockerfile:1

FROM node:22-slim AS build

WORKDIR /app
COPY package.json pnpm-lock.yaml ./
RUN corepack enable && corepack prepare pnpm@11.3.0 --activate \
    && pnpm install --frozen-lockfile

COPY . .

# Vite inlines these at build time, so they are baked into the bundle rather than read at runtime.
# Both are public by design — see .env.example.
ARG VITE_SUPABASE_URL
ARG VITE_SUPABASE_PUBLISHABLE_KEY
RUN pnpm run build


FROM nginx:1.29-alpine

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
