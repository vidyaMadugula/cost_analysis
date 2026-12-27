FROM node:20-alpine
WORKDIR /app
COPY package.json package-lock.json* ./
RUN npm ci || npm install
COPY . .
RUN npm run build
# `vite preview` serves the built bundle and proxies /api to the internal backend
# (VITE_BACKEND_SERVICE_URL / VITE_BACKEND_SERVICE_PORT); nothing secret is compiled in.
EXPOSE 5020
USER node
CMD ["npx", "vite", "preview", "--host", "0.0.0.0", "--port", "5020"]
