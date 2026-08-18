# Dealmate frontend - Next.js standalone runner
# Fixes HOSTNAME env bug: Docker sets HOSTNAME to container ID at runtime,
# which overrides ENV HOSTNAME=0.0.0.0 and makes Next bind to ip-10-0-xxx:3000
# instead of 0.0.0.0. Fixed via sh -c "HOSTNAME=0.0.0.0 exec node server.js"
# See AWS tab t.8uon66l414sb - first dealmate-web create failed TCP health check.

# Stage 1: deps
FROM node:20-alpine AS deps
RUN apk add --no-cache libc6-compat
WORKDIR /app
COPY package.json package-lock.json* ./
RUN npm ci --no-audit --no-fund

# Stage 2: builder
FROM node:20-alpine AS builder
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY . .
# NEXT_PUBLIC_API_BASE is baked at build time for client components
# Prod CloudFront: https://d2bwmbm0dvvreb.cloudfront.net
# Override via build arg if needed
ARG NEXT_PUBLIC_API_BASE=https://d2bwmbm0dvvreb.cloudfront.net
ENV NEXT_PUBLIC_API_BASE=$NEXT_PUBLIC_API_BASE
RUN npm run build

# Stage 3: runner - minimal production image
FROM node:20-alpine AS runner
WORKDIR /app
ENV NODE_ENV=production
# Don't set HOSTNAME via ENV - Docker overrides it at runtime.
# We set it explicitly in CMD via sh -c wrapper (see below).

RUN addgroup --system --gid 1001 nodejs
RUN adduser --system --uid 1001 nextjs

COPY --from=builder /app/public ./public
COPY --from=builder --chown=nextjs:nodejs /app/.next/standalone ./
COPY --from=builder --chown=nextjs:nodejs /app/.next/static ./.next/static

USER nextjs

EXPOSE 3000
ENV PORT=3000

# Critical fix from AWS tab: HOSTNAME must be 0.0.0.0 at exec time,
# not baked as ENV (Docker runtime overwrites it with container ID)
CMD ["sh", "-c", "HOSTNAME=0.0.0.0 exec node server.js"]
