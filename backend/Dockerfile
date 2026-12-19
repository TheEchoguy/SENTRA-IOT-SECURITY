FROM node:22-alpine AS dash-build
WORKDIR /app/dashboard
COPY dashboard/package*.json ./
RUN npm install
COPY dashboard/ ./
RUN npm run build

FROM node:22-alpine
WORKDIR /app/backend
COPY backend/package*.json ./
RUN npm install --omit=dev
COPY backend/ ./
COPY --from=dash-build /app/dashboard/dist /app/dashboard/dist
COPY contracts/ /app/contracts/

ENV NODE_ENV=production
ENV PORT=3000
ENV STATIC_DIR=/app/dashboard/dist
EXPOSE 3000

CMD ["node", "src/server.js"]
