FROM node:20-alpine AS build

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY index.html tsconfig.json vite.config.* serve.py ./
COPY src ./src

RUN npm run build

FROM python:3.12-slim

WORKDIR /app

COPY --from=build /app/dist ./dist
COPY --from=build /app/serve.py ./serve.py

EXPOSE 80

CMD ["python", "serve.py"]
