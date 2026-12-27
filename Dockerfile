FROM node:22-alpine
WORKDIR /app
COPY server/ ./server/
USER node
ENV HOST=0.0.0.0 PORT=8787
EXPOSE 8787
CMD ["node","server/signal-only.js"]
