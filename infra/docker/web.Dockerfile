# The investigator screen (spec 12). Build context: the repo root.
FROM node:22-alpine AS build
ENV NEXT_TELEMETRY_DISABLED=1 COREPACK_ENABLE_DOWNLOAD_PROMPT=0
WORKDIR /web
COPY app/web/package.json app/web/pnpm-lock.yaml app/web/pnpm-workspace.yaml ./
RUN corepack enable && pnpm install --frozen-lockfile
COPY app/web ./
# The browser calls the API directly, so this is the API's address as the browser sees it.
ARG NEXT_PUBLIC_API_URL=http://localhost:8000
ENV NEXT_PUBLIC_API_URL=$NEXT_PUBLIC_API_URL
RUN pnpm build

FROM node:22-alpine
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 HOSTNAME=0.0.0.0 PORT=3000
WORKDIR /web
COPY --from=build /web/.next/standalone ./
COPY --from=build /web/.next/static ./.next/static
USER node
EXPOSE 3000
CMD ["node", "server.js"]
