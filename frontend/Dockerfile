# --- Desenvolvimento: código montado por volume, HMR do Vite ---------------------
FROM node:22-alpine AS dev
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci && npm cache clean --force
EXPOSE 5173
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]

# --- Build de produção -------------------------------------------------------------
FROM dev AS build
COPY . .
RUN npm run build

# --- Produção: arquivos estáticos + proxy de /api para o backend -------------------
FROM nginxinc/nginx-unprivileged:1.29-alpine AS prod
COPY docker/security-headers.conf /etc/nginx/snippets/security-headers.conf
COPY docker/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080
